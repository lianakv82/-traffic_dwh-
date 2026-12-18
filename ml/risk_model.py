"""Модель машинного обучения «риск гибели в ДТП» и её анализ.

Бизнес-гипотеза: вероятность гибели людей в ДТП определяется условиями, которые известны заранее и на которые
можно повлиять, — тёмное время суток без освещения, участок трассы вне населённого пункта, выезд на встречную
полосу и превышение скорости, наезд на пешехода в тёмное время. В таких условиях доля ДТП с погибшими
в разы выше средней, поэтому модель, оценивающая вероятность гибели по этим условиям, позволяет ранжировать
субъекты, участки и условия для профилактических мер (освещение, разделительные ограждения, контроль скорости).

Режимы:
  python -m ml.risk_model            — полный анализ: разведочный и корреляционно-регрессионный анализ,
                                       сравнение четырёх алгоритмов, отчёт docs/ml/отчёт_ml.md и рисунки;
  train_and_score() (задача DAG)     — обучение выбранного алгоритма на всех годах, кроме последнего,
                                       проверка на последнем году, запись метрик и прогноза в mart.ml_*.
"""
import json
import logging
import os
import time
from pathlib import Path

import lightgbm as lgb
import matplotlib
import numpy as np
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.ticker  # noqa: E402
from scipy import stats  # noqa: E402
from sklearn.calibration import calibration_curve  # noqa: E402
from sklearn.compose import ColumnTransformer  # noqa: E402
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier  # noqa: E402
from sklearn.impute import SimpleImputer  # noqa: E402
from sklearn.inspection import permutation_importance  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402
from sklearn.metrics import (  # noqa: E402
    average_precision_score,
    brier_score_loss,
    f1_score,
    precision_recall_curve,
    precision_score,
    recall_score,
    roc_auc_score,
    roc_curve,
)
from sklearn.pipeline import make_pipeline  # noqa: E402
from sklearn.preprocessing import OneHotEncoder, StandardScaler  # noqa: E402

from ml.dataset import BOOLEAN, CATEGORICAL, FEATURES, NUMERIC, TARGET, load_dataset  # noqa: E402

log = logging.getLogger("ml")
BASE = Path(__file__).resolve().parent.parent
OUT = BASE / "docs/ml"
SEED = 42

# Оформление рисунков: одна ось, тонкие метки, приглушённая сетка; категориальные цвета в фиксированном порядке.
BLUE, ORANGE, AQUA, YELLOW = "#257de0", "#f47230", "#00b894", "#f2a600"
GRAY = "#666666"
plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 10, "axes.spines.top": False, "axes.spines.right": False,
    "axes.edgecolor": "#bbbbbb", "axes.grid": True, "grid.color": "#e6e6e6", "grid.linewidth": 0.6,
    "axes.axisbelow": True, "axes.titlesize": 11, "axes.titleweight": "bold", "figure.dpi": 150,
    "savefig.bbox": "tight", "legend.frameon": False,
})

RU = {  # подписи признаков на русском для рисунков и отчёта
    "day_type": "Тип дня", "season": "Сезон", "part_of_day": "Время суток", "region_name": "Субъект РФ",
    "federal_district": "Федеральный округ", "accident_type": "Вид ДТП", "type_group": "Группа вида ДТП",
    "light": "Освещённость", "weather_group": "Погода", "is_dark": "Тёмное время", "is_lit": "Освещение включено",
    "near_crossing": "Пешеходный переход рядом", "near_intersection": "Перекрёсток рядом",
    "near_stop": "Остановка рядом", "near_school": "Школа / детское учреждение рядом",
    "on_open_road": "Перегон без объектов", "has_road_defect": "Недостатки дороги",
    "has_surface_defect": "Дефекты покрытия, содержания", "has_marking_defect": "Недостатки разметки, знаков",
    "has_lighting_defect": "Недостатки освещения", "has_pedestrians": "Есть пешеходы", "has_children": "Есть дети",
    "has_cyclists": "Есть велосипедисты", "has_motorcyclists": "Есть мотоциклисты",
    "has_public_transport": "Общественный транспорт", "is_road_km": "Трасса (адрес с километром)",
    "any_speeding": "Нарушение скоростного режима", "any_oncoming": "Выезд на встречную / обгон",
    "pedestrian_violation": "Нарушение пешеходом", "has_truck": "Грузовой автомобиль",
    "has_moto": "Мототехника", "has_bus": "Автобус, ОТ", "has_bike_sim": "Велосипед, СИМ", "month": "Месяц",
    "weekday_num": "День недели", "hour": "Час", "participants_count": "Число участников",
    "vehicles_count": "Число ТС", "drivers": "Число водителей", "pedestrians": "Число пешеходов",
    "passengers": "Число пассажиров", "min_experience": "Минимальный стаж водителя",
    "male_driver_share": "Доля водителей-мужчин", "avg_vehicle_age": "Средний возраст ТС",
}

# Число потоков обучения. Все логические ядра (n_jobs=-1) дают перегрузку потоков OpenMP: в контейнере на 32 ядрах
# обучение LightGBM шло в сотни раз медленнее, чем на 16 потоках. По умолчанию — половина ядер, не больше 16.
ML_THREADS = int(os.environ.get("ML_THREADS") or max(1, min(16, (os.cpu_count() or 2) // 2)))

LGB_PARAMS = dict(objective="binary", learning_rate=0.05, num_leaves=127, min_child_samples=200,
                  subsample=0.8, subsample_freq=1, colsample_bytree=0.8, reg_lambda=1.0,
                  n_estimators=3000, random_state=SEED, verbose=-1, n_jobs=ML_THREADS)


def pct(x, digits=1):
    return f"{100 * x:.{digits}f}".replace(".", ",")


def num(x, digits=3):
    return f"{x:.{digits}f}".replace(".", ",")


# =================================================================== разведочный анализ
def eda(df: pd.DataFrame) -> dict:
    res = {"rows": len(df), "base_rate": float(df[TARGET].mean()),
           "years": [int(df.year.min()), int(df.year.max())]}

    # 1. Динамика: число ДТП и доля ДТП с погибшими по годам (два рисунка — две разные шкалы).
    by_year = df.groupby("year").agg(accidents=(TARGET, "size"), fatal=(TARGET, "mean"))
    fig, axes = plt.subplots(1, 2, figsize=(11, 3.6))
    axes[0].bar(by_year.index, by_year.accidents / 1000, color=BLUE, width=0.7)
    axes[0].set_title("Число ДТП, тыс.")
    axes[1].plot(by_year.index, by_year.fatal * 100, color=BLUE, lw=2, marker="o", ms=5)
    axes[1].set_title("Доля ДТП с погибшими, %")
    for ax in axes:
        ax.set_xticks(by_year.index)
        ax.tick_params(axis="x", labelrotation=45)
    fig.savefig(OUT / "01_динамика.png")
    plt.close(fig)
    res["by_year"] = {int(k): [int(v.accidents), float(v.fatal)] for k, v in by_year.iterrows()}

    # 2. Доля ДТП с погибшими по ключевым факторам гипотезы.
    factors = [
        ("light", "Освещённость"), ("is_road_km", "Место ДТП"), ("part_of_day", "Время суток"),
        ("any_oncoming", "Выезд на встречную / обгон"), ("any_speeding", "Нарушение скорости"),
        ("type_group", "Группа вида ДТП"),
    ]
    labels = {"is_road_km": {0: "Населённый пункт", 1: "Трасса (км)"},
              "any_oncoming": {0: "Нет", 1: "Да"}, "any_speeding": {0: "Нет", 1: "Да"}}
    fig, axes = plt.subplots(3, 2, figsize=(11, 10))
    res["factor_rates"] = {}
    for ax, (col, title) in zip(axes.ravel(), factors):
        g = df.groupby(col, observed=True)[TARGET].agg(["mean", "size"])
        g = g[g["size"] >= 1000].sort_values("mean")
        names = [labels.get(col, {}).get(i, str(i)) for i in g.index]
        names = [n.replace("В темное время суток, ", "Темно, ") for n in names]
        colors = [ORANGE if v > 1.5 * res["base_rate"] else BLUE for v in g["mean"]]
        ax.barh(names, g["mean"] * 100, color=colors, height=0.6)
        ax.axvline(res["base_rate"] * 100, color=GRAY, lw=1, ls="--")
        for y, v in enumerate(g["mean"]):
            ax.text(v * 100 + 0.3, y, pct(v), va="center", fontsize=9)
        ax.set_title(title)
        ax.set_xlabel("Доля ДТП с погибшими, %")
        res["factor_rates"][col] = {n: [float(m), int(s)] for n, m, s in zip(names, g["mean"], g["size"])}
    fig.suptitle("Пунктир — средняя доля по всем ДТП; оранжевый — выше средней в 1,5 раза и более",
                 fontsize=9, color=GRAY, y=0.995)
    fig.tight_layout()
    fig.savefig(OUT / "02_факторы.png")
    plt.close(fig)

    # 3. Час × освещённость: где и когда гибнут.
    pivot = (df[df.light.isin(["Светлое время суток", "В темное время суток, освещение включено",
                               "В темное время суток, освещение отсутствует"])]
             .pivot_table(index="light", columns="hour", values=TARGET, aggfunc="mean", observed=True))
    fig, ax = plt.subplots(figsize=(11, 2.6))
    im = ax.imshow(pivot.values * 100, aspect="auto", cmap="Blues")
    ax.set_yticks(range(len(pivot.index)), [s.replace("В темное время суток, ", "Темно, ") for s in pivot.index])
    ax.set_xticks(range(24), [str(int(h)) for h in pivot.columns])
    ax.set_xlabel("Час суток")
    ax.grid(False)
    fig.colorbar(im, ax=ax, label="Доля с погибшими, %")
    fig.savefig(OUT / "03_час_освещение.png")
    plt.close(fig)
    return res


# =================================================================== корреляционный анализ
def cramers_v(x: pd.Series, y: pd.Series) -> float:
    table = pd.crosstab(x, y)
    chi2 = stats.chi2_contingency(table, correction=False)[0]
    n = table.values.sum()
    r, k = table.shape
    return float(np.sqrt(chi2 / (n * (min(r, k) - 1))))


def correlation(df: pd.DataFrame) -> dict:
    res = {}
    # Связь каждого признака с целевой: V Крамера (категориальные и бинарные), ранговая корреляция Спирмена
    # с бинарной целевой (числовые). Для бинарного признака V Крамера = |φ|.
    assoc = {}
    for c in CATEGORICAL + BOOLEAN:
        assoc[c] = cramers_v(df[c], df[TARGET])
    for c in NUMERIC:
        s = df[[c, TARGET]].dropna()
        assoc[c] = abs(stats.spearmanr(s[c], s[TARGET])[0])
    assoc = pd.Series(assoc).sort_values()
    res["association"] = assoc.sort_values(ascending=False).round(4).to_dict()
    top = assoc.tail(20)
    fig, ax = plt.subplots(figsize=(9, 6.5))
    ax.barh([RU[c] for c in top.index], top.values, color=BLUE, height=0.6)
    for y, v in enumerate(top.values):
        ax.text(v + 0.003, y, num(v), va="center", fontsize=8)
    ax.set_xlabel("Сила связи с гибелью в ДТП (V Крамера / |ρ Спирмена|)")
    fig.savefig(OUT / "04_связь_с_целевой.png")
    plt.close(fig)

    # Матрица корреляций Спирмена между числовыми и бинарными признаками (мультиколлинеарность).
    cols = ["is_dark", "is_lit", "is_road_km", "on_open_road", "near_crossing", "near_intersection",
            "any_speeding", "any_oncoming", "has_pedestrians", "pedestrians", "participants_count",
            "vehicles_count", "drivers", "passengers", "hour", "min_experience", "avg_vehicle_age", TARGET]
    sample = df[cols].sample(200_000, random_state=SEED)
    corr = sample.corr(method="spearman")
    fig, ax = plt.subplots(figsize=(10, 8.5))
    im = ax.imshow(corr.values, cmap="RdBu_r", vmin=-1, vmax=1)
    names = [RU.get(c, "Гибель в ДТП") for c in cols]
    ax.set_xticks(range(len(cols)), names, rotation=90, fontsize=8)
    ax.set_yticks(range(len(cols)), names, fontsize=8)
    ax.grid(False)
    for i in range(len(cols)):
        for j in range(len(cols)):
            v = corr.values[i, j]
            if abs(v) >= 0.3 and i != j:
                ax.text(j, i, f"{v:.1f}".replace(".", ","), ha="center", va="center", fontsize=6,
                        color="white" if abs(v) > 0.6 else "black")
    fig.colorbar(im, ax=ax, shrink=0.8, label="ρ Спирмена")
    fig.savefig(OUT / "05_корреляции.png")
    plt.close(fig)
    strong = [(names[i], names[j], round(float(corr.values[i, j]), 2))
              for i in range(len(cols)) for j in range(i + 1, len(cols)) if abs(corr.values[i, j]) >= 0.6]
    res["strong_pairs"] = strong
    return res


# =================================================================== регрессионный анализ (логит)
def regression(df: pd.DataFrame) -> dict:
    """Логистическая регрессия на подвыборке 400 тыс. ДТП: отношения шансов факторов гипотезы при прочих равных."""
    import statsmodels.api as sm

    s = df.sample(400_000, random_state=SEED).copy()
    s["dark_no_light"] = ((s.is_dark == 1) & (s.is_lit == 0)).astype(int)
    s["dark_lit"] = ((s.is_dark == 1) & (s.is_lit == 1)).astype(int)
    s["night"] = s.hour.isin([0, 1, 2, 3, 4, 5]).astype(int)
    s["weekend"] = s.day_type.isin(["Выходной", "Праздничный"]).astype(int)
    s["pedestrian_hit"] = (s.type_group == "Наезд на человека").astype(int)
    s["rollover"] = (s.type_group == "Съезд и опрокидывание").astype(int)
    s["collision"] = (s.type_group == "Столкновение").astype(int)
    s["bad_weather"] = s.weather_group.isin(["Осадки", "Туман", "Метель и ветер"]).astype(int)
    x_cols = ["dark_no_light", "dark_lit", "is_road_km", "on_open_road", "any_oncoming", "any_speeding",
              "pedestrian_hit", "rollover", "collision", "night", "weekend", "bad_weather", "has_road_defect",
              "near_crossing", "has_truck", "has_moto", "has_children"]
    names = {"dark_no_light": "Темно, освещения нет / не включено", "dark_lit": "Темно, освещение включено",
             "night": "Ночь (0–5 ч)", "weekend": "Выходной / праздничный день",
             "pedestrian_hit": "Наезд на человека", "rollover": "Съезд и опрокидывание",
             "collision": "Столкновение", "bad_weather": "Осадки, туман, метель", **RU}
    X = sm.add_constant(s[x_cols].astype(float))
    model = sm.Logit(s[TARGET].astype(float), X).fit(disp=0, cov_type="HC3")
    ci = model.conf_int()
    table = pd.DataFrame({"coef": model.params, "or": np.exp(model.params), "or_low": np.exp(ci[0]),
                          "or_high": np.exp(ci[1]), "p": model.pvalues}).drop("const")
    (OUT / "logit_summary.txt").write_text(str(model.summary()), encoding="utf-8")

    t = table.sort_values("or")
    fig, ax = plt.subplots(figsize=(9, 6))
    y = np.arange(len(t))
    colors = [ORANGE if v > 1 else BLUE for v in t["or"]]
    ax.hlines(y, t.or_low, t.or_high, color=colors, lw=2)
    ax.scatter(t["or"], y, color=colors, s=36, zorder=3)
    ax.axvline(1, color=GRAY, lw=1, ls="--")
    ax.set_xscale("log")
    ticks = [0.5, 0.7, 1, 1.5, 2, 3, 4]
    ax.set_xticks(ticks, [str(v).replace(".", ",") for v in ticks])
    ax.xaxis.set_minor_formatter(matplotlib.ticker.NullFormatter())
    ax.set_yticks(y, [names[c] for c in t.index])
    for yi, v in zip(y, t["or"]):
        ax.text(v, yi + 0.3, num(v, 2), ha="center", fontsize=8)
    ax.set_xlabel("Отношение шансов гибели (логарифмическая шкала), 95 % доверительный интервал")
    fig.savefig(OUT / "06_отношения_шансов.png")
    plt.close(fig)
    return {"pseudo_r2": float(model.prsquared), "n": int(model.nobs),
            "table": {names[k]: {kk: float(vv) for kk, vv in row.items()} for k, row in table.iterrows()}}


# =================================================================== подготовка и модели
def split(df: pd.DataFrame):
    """Разбиение по времени (без утечки будущего): обучение — до предпоследнего года, проверка (ранняя
    остановка, выбор порога) — предпоследний год, тест — два последних года."""
    last = int(df.year.max())
    train = df[df.year <= last - 3]
    valid = df[df.year == last - 2]
    test = df[df.year >= last - 1]
    return train, valid, test


def prepare(df: pd.DataFrame) -> pd.DataFrame:
    """Подготовка признаков по результатам анализа: пропуски стажа и возраста ТС заполняет модель
    (для линейных — медиана + индикатор), выбросы ограничены, редкие виды ДТП объединены."""
    df = df.copy()
    df["min_experience"] = df["min_experience"].clip(upper=60)
    df["avg_vehicle_age"] = df["avg_vehicle_age"].clip(upper=50)
    for c in ["participants_count", "vehicles_count", "drivers", "pedestrians", "passengers"]:
        df[c] = df[c].clip(upper=20)
    rare = df["accident_type"].value_counts()
    rare = rare[rare < 1000].index
    df["accident_type"] = df["accident_type"].astype(str).where(~df["accident_type"].isin(rare), "Прочие редкие виды")
    df["accident_type"] = df["accident_type"].astype("category")
    return df


def metrics(y, p, threshold) -> dict:
    pred = (p >= threshold).astype(int)
    order = np.argsort(-p)
    top = order[: len(p) // 10]
    return {"roc_auc": roc_auc_score(y, p), "pr_auc": average_precision_score(y, p), "brier": brier_score_loss(y, p),
            "f1": f1_score(y, pred), "precision": precision_score(y, pred), "recall": recall_score(y, pred),
            "threshold": threshold, "lift_top10": float(np.mean(np.asarray(y)[top]) / np.mean(y))}


def best_threshold(y, p) -> float:
    prec, rec, thr = precision_recall_curve(y, p)
    f1 = 2 * prec * rec / np.clip(prec + rec, 1e-9, None)
    return float(thr[np.argmax(f1[:-1])])


def linear_pipeline():
    pre = ColumnTransformer([
        ("cat", OneHotEncoder(handle_unknown="ignore", min_frequency=200), CATEGORICAL),
        ("bool", "passthrough", BOOLEAN),
        ("num", make_pipeline(SimpleImputer(strategy="median", add_indicator=True), StandardScaler()), NUMERIC),
    ])
    return make_pipeline(pre, LogisticRegression(max_iter=2000, C=1.0))


def train_lgb(train, valid):
    model = lgb.LGBMClassifier(**LGB_PARAMS)
    model.fit(train[FEATURES], train[TARGET], eval_set=[(valid[FEATURES], valid[TARGET])],
              eval_metric="average_precision", callbacks=[lgb.early_stopping(100, verbose=False)])
    return model


def compare_models(df: pd.DataFrame) -> tuple[dict, object, pd.DataFrame]:
    train, valid, test = split(df)
    res, curves = {}, {}
    candidates = {}

    t0 = time.time()
    lr = linear_pipeline().fit(train[FEATURES], train[TARGET])
    candidates["Логистическая регрессия"] = (lr, time.time() - t0)

    # Случайный лес: one-hot для категорий; обучение на подвыборке 400 тыс. ДТП (объём памяти и время).
    t0 = time.time()
    sub = train.sample(400_000, random_state=SEED)
    rf = make_pipeline(
        ColumnTransformer([("cat", OneHotEncoder(handle_unknown="ignore", min_frequency=200), CATEGORICAL),
                           ("rest", SimpleImputer(strategy="median"), BOOLEAN + NUMERIC)]),
        RandomForestClassifier(n_estimators=300, min_samples_leaf=50, max_features="sqrt", n_jobs=ML_THREADS,
                               random_state=SEED))
    rf.fit(sub[FEATURES], sub[TARGET])
    candidates["Случайный лес"] = (rf, time.time() - t0)

    t0 = time.time()
    hgb = HistGradientBoostingClassifier(learning_rate=0.08, max_leaf_nodes=63, min_samples_leaf=200,
                                         max_iter=1000, early_stopping=True, validation_fraction=0.1,
                                         categorical_features="from_dtype", random_state=SEED)
    hgb.fit(train[FEATURES], train[TARGET])
    candidates["Градиентный бустинг (HistGB, scikit-learn)"] = (hgb, time.time() - t0)

    t0 = time.time()
    lg = train_lgb(train, valid)
    candidates["Градиентный бустинг (LightGBM)"] = (lg, time.time() - t0)

    for name, (model, sec) in candidates.items():
        p_valid = model.predict_proba(valid[FEATURES])[:, 1]
        thr = best_threshold(valid[TARGET], p_valid)
        p_test = model.predict_proba(test[FEATURES])[:, 1]
        m = metrics(test[TARGET], p_test, thr)
        m["train_sec"] = round(sec, 1)
        res[name] = m
        curves[name] = p_test
        log.info("%s: %s", name, {k: round(v, 4) for k, v in m.items()})

    # Кривые ROC и PR на тестовой выборке.
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.5))
    colors = [BLUE, ORANGE, AQUA, YELLOW]
    for (name, p), c in zip(curves.items(), colors):
        fpr, tpr, _ = roc_curve(test[TARGET], p)
        prec, rec, _ = precision_recall_curve(test[TARGET], p)
        axes[0].plot(fpr, tpr, color=c, lw=2, label=f"{name} ({num(res[name]['roc_auc'])})")
        axes[1].plot(rec, prec, color=c, lw=2, label=f"{name} ({num(res[name]['pr_auc'])})")
    axes[0].plot([0, 1], [0, 1], color=GRAY, lw=1, ls="--")
    axes[0].set(title="ROC-кривая (ROC-AUC)", xlabel="Доля ложных срабатываний", ylabel="Полнота")
    axes[1].axhline(test[TARGET].mean(), color=GRAY, lw=1, ls="--")
    axes[1].set(title="Кривая точность–полнота (PR-AUC)", xlabel="Полнота", ylabel="Точность")
    for ax in axes:
        ax.legend(fontsize=7, loc="lower right" if ax is axes[0] else "upper right")
    fig.savefig(OUT / "07_roc_pr.png")
    plt.close(fig)

    best = max(res, key=lambda k: res[k]["pr_auc"])
    return res, candidates[best][0], test.assign(score=curves[best]), best


def interpret(model, test: pd.DataFrame) -> dict:
    """Перестановочная важность признаков (рост ошибки при перемешивании) и калибровка вероятностей."""
    s = test.sample(60_000, random_state=SEED)
    imp = permutation_importance(model, s[FEATURES], s[TARGET], scoring="average_precision", n_repeats=3,
                                 random_state=SEED, n_jobs=1)
    imp = pd.Series(imp.importances_mean, index=FEATURES).sort_values()
    top = imp.tail(18)
    fig, ax = plt.subplots(figsize=(9, 6.5))
    ax.barh([RU[c] for c in top.index], top.values, color=BLUE, height=0.6)
    ax.set_xlabel("Снижение PR-AUC при перемешивании признака")
    fig.savefig(OUT / "08_важность_признаков.png")
    plt.close(fig)

    frac, mean_p = calibration_curve(test[TARGET], test["score"], n_bins=15, strategy="quantile")
    fig, ax = plt.subplots(figsize=(5.5, 5))
    ax.plot([0, mean_p.max()], [0, mean_p.max()], color=GRAY, lw=1, ls="--", label="Идеальная калибровка")
    ax.plot(mean_p, frac, color=BLUE, lw=2, marker="o", ms=5, label="Модель")
    ax.set(xlabel="Прогнозная вероятность гибели", ylabel="Фактическая доля ДТП с погибшими")
    ax.legend()
    fig.savefig(OUT / "09_калибровка.png")
    plt.close(fig)

    # Децили риска: фактическая доля ДТП с погибшими по десяти группам прогноза.
    dec = pd.qcut(test["score"].rank(method="first"), 10, labels=range(1, 11))
    by_dec = test.groupby(dec, observed=True)[TARGET].agg(["mean", "sum", "size"])
    fig, ax = plt.subplots(figsize=(8, 3.8))
    ax.bar(by_dec.index.astype(int), by_dec["mean"] * 100, color=[BLUE] * 9 + [ORANGE], width=0.7)
    ax.axhline(test[TARGET].mean() * 100, color=GRAY, lw=1, ls="--")
    for x, v in zip(by_dec.index.astype(int), by_dec["mean"]):
        ax.text(x, v * 100 + 0.5, pct(v), ha="center", fontsize=8)
    ax.set(xlabel="Дециль прогноза риска (10 — наибольший)", ylabel="Доля ДТП с погибшими, %")
    ax.set_xticks(range(1, 11))
    fig.savefig(OUT / "10_децили_риска.png")
    plt.close(fig)
    top_share = float(by_dec["sum"].iloc[-2:].sum() / by_dec["sum"].sum())
    return {"importance": imp.sort_values(ascending=False).round(5).to_dict(),
            "deciles": {int(k): [float(v["mean"]), int(v["sum"]), int(v["size"])] for k, v in by_dec.iterrows()},
            "top20_share_of_fatal": top_share}


# =================================================================== интеграция в пайплайн (задача DAG)
def risk_band(p: np.ndarray, base: float) -> np.ndarray:
    return np.select([p < base * 0.5, p < base * 1.5, p < base * 3], ["Низкий", "Средний", "Высокий"],
                     "Очень высокий")


def train_and_score(**_) -> None:
    """Обучить LightGBM на всех годах, кроме последнего (ранняя остановка — по предпоследнему), проверить на
    последнем году, записать метрики, важность признаков и прогноз риска ДТП последнего года в mart.ml_*."""
    from psycopg2.extras import execute_values

    from etl.db import cursor, logged_step

    with logged_step("ml:risk_model", "dwh") as counters:
        df = prepare(load_dataset())
        last = int(df.year.max())
        train, valid, test = df[df.year <= last - 2], df[df.year == last - 1], df[df.year == last]
        model = train_lgb(train, valid)
        p_valid = model.predict_proba(valid[FEATURES])[:, 1]
        thr = best_threshold(valid[TARGET], p_valid)
        p = model.predict_proba(test[FEATURES])[:, 1]
        m = metrics(test[TARGET], p, thr)
        base = float(train[TARGET].mean())
        gain = pd.Series(model.booster_.feature_importance("gain"), index=FEATURES)
        gain = gain / gain.sum()
        with cursor() as cur:
            cur.execute("UPDATE mart.ml_model_run SET is_current = false WHERE is_current")
            cur.execute(
                "INSERT INTO mart.ml_model_run (model_name, train_rows, test_rows, train_period, test_period, roc_auc,"
                " pr_auc, brier, f1, precision_at, recall_at, threshold, base_rate) VALUES "
                "(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING run_id",
                ("LightGBM", len(train), len(test), f"{int(train.year.min())}–{last - 2}", str(last),
                 m["roc_auc"], m["pr_auc"], m["brier"], m["f1"], m["precision"], m["recall"], thr, base))
            run_id = cur.fetchone()[0]
            execute_values(cur, "INSERT INTO mart.ml_feature_importance VALUES %s",
                           [(run_id, RU[f], float(v)) for f, v in gain.items()])
            cur.execute("TRUNCATE mart.ml_accident_risk")
            out = pd.DataFrame({
                "accident_id": test.accident_id.astype(int), "run_id": run_id, "year": test.year.astype(int),
                "region_name": test.region_name.astype(str), "federal_district": test.federal_district.astype(str),
                "accident_type": test.accident_type.astype(str), "latitude": test.latitude.astype(float),
                "longitude": test.longitude.astype(float), "risk_score": np.round(p, 4),
                "risk_band": risk_band(p, base), "is_fatal": test[TARGET].astype(bool)})
            out = out.astype(object).where(out.notna(), None)
            rows = [tuple(v.item() if hasattr(v, "item") else v for v in r) for r in out.itertuples(index=False)]
            execute_values(cur, "INSERT INTO mart.ml_accident_risk VALUES %s", rows, page_size=10_000)
        counters["rows_in"] = len(train)
        counters["rows_out"] = len(test)
        log.info("Модель риска: ROC-AUC %.4f, PR-AUC %.4f на %s году", m["roc_auc"], m["pr_auc"], last)


# =================================================================== полный анализ и отчёт
def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    OUT.mkdir(parents=True, exist_ok=True)
    cache = BASE / "data/ml/accidents.parquet"
    df = pd.read_parquet(cache) if cache.exists() else load_dataset()
    for c in CATEGORICAL:
        df[c] = df[c].astype("category")
    log.info("Набор: %d ДТП, %d признаков", len(df), len(FEATURES))
    result = {"eda": eda(df), "correlation": correlation(df), "regression": regression(df)}
    dfp = prepare(df)
    train, valid, test = split(dfp)
    result["split"] = {"train": [len(train), int(train.year.min()), int(train.year.max())],
                       "valid": [len(valid), int(valid.year.min())],
                       "test": [len(test), int(test.year.min()), int(test.year.max())],
                       "rates": [float(train[TARGET].mean()), float(valid[TARGET].mean()), float(test[TARGET].mean())]}
    models, best_model, scored, best = compare_models(dfp)
    result["models"] = models
    result["best"] = best
    result["interpret"] = interpret(best_model, scored)
    if hasattr(best_model, "best_iteration_"):
        result["best_iteration"] = int(best_model.best_iteration_)
    (OUT / "metrics.json").write_text(json.dumps(result, ensure_ascii=False, indent=1, default=float),
                                      encoding="utf-8")
    log.info("Лучшая модель: %s", best)


if __name__ == "__main__":
    main()
