"""Grouped ordinal-CV design and new-participant predictive integration.

The same country-specific Logan model is fit on training participants. Test
responses are scored jointly per new participant, integrating one shared set
of random effects across all their trials; no test response estimates effects.
"""
import csv
import hashlib
import json
from pathlib import Path

PREDICTORS = ["univ_agg_welfare", "one_cut_agg_welfare", "one_cut_inequality", "ordinal_harm"]
POPULATION = ["cutpoints", "sigma_delta", "mu_slopes", "sigma_slopes"]
SLOPE_DF = 14.0


def read_csv(path):
    with Path(path).open(newline="", encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def participant_seed(seed, fold, subset, uid, block=0):
    text = json.dumps([int(seed), int(fold), subset, uid, int(block)])
    return int.from_bytes(hashlib.sha256(text.encode()).digest()[:8], "little")


def assemble_design(trials, scores, covariates, folds, model, subset, heldout_fold):
    import numpy as np
    score_map = {row["stimulus"]: row for row in scores}
    cov_map = {row["stimulus"]: row for row in covariates}
    if len(score_map) != 39 or len(cov_map) != 39 or set(score_map) != set(cov_map):
        raise ValueError("Need exactly the same 39 unique stimuli in scores/covariates")
    fold_map = {row["participant_uid"]: row for row in folds}
    if len(fold_map) != len(folds):
        raise ValueError("Duplicate participant in frozen folds")
    if {int(row["fold"]) for row in folds} != set(range(5)):
        raise ValueError("Frozen folds must be 0..4")
    seen_trials, clean = set(), []
    for row in trials:
        if row["trial_id"] in seen_trials:
            raise ValueError("Duplicate trial ID")
        seen_trials.add(row["trial_id"])
        uid = row["participant_uid"]
        if uid not in fold_map or row["country"] != fold_map[uid]["country"]:
            raise ValueError("Participant/fold country mismatch")
        if row.get("trial_type", "main") != "main" or row.get("is_repeat_trial", "false").lower() != "false" or row.get("excluded", "false").lower() != "false":
            raise ValueError("Input trial export contains excluded/repeat/non-main trials")
        stimulus = row["stimulus"]
        if stimulus not in score_map:
            raise ValueError("Trial stimulus missing from frozen scores")
        if subset == "dopt" and score_map[stimulus]["in_d_optimal"].lower() not in {"true", "1", "yes"}:
            continue
        y = int(row["answer"]) - 1
        if not 0 <= y <= 4:
            raise ValueError("Ordinal answers must be raw 1..5")
        x = [float(score_map[stimulus][model])] + [float(cov_map[stimulus][p]) for p in PREDICTORS[1:]]
        if not np.isfinite(x).all():
            raise ValueError("Nonfinite covariate")
        clean.append(dict(uid=uid, country=row["country"], y=y, x=x,
                          fold=int(fold_map[uid]["fold"])))
    train = [row for row in clean if row["fold"] != heldout_fold]
    test = [row for row in clean if row["fold"] == heldout_fold]
    if not train or not test:
        raise ValueError("Empty training or held-out partition")
    train_uids, test_uids = {r["uid"] for r in train}, {r["uid"] for r in test}
    if train_uids & test_uids:
        raise ValueError("Participant leakage")
    countries = sorted({row["country"] for row in train})
    if set(countries) != {row["country"] for row in test}:
        raise ValueError("Every held-out country needs training observations")
    country_index = {name: i for i, name in enumerate(countries)}
    individuals = sorted(train_uids)
    individual_index = {name: i for i, name in enumerate(individuals)}
    uid_country = {}
    for row in train:
        if uid_country.setdefault(row["uid"], row["country"]) != row["country"]:
            raise ValueError("Participant has multiple countries")
    x_train = np.asarray([r["x"] for r in train], dtype=float)
    center, scale = x_train.mean(axis=0), x_train.std(axis=0, ddof=1)
    if not np.isfinite(scale).all() or (scale <= 0).any():
        raise ValueError("Constant training predictor")
    design = dict(
        x_train=(x_train - center) / scale,
        y_train=np.asarray([r["y"] for r in train], dtype=int),
        country_train=np.asarray([country_index[r["country"]] for r in train]),
        individual_train=np.asarray([individual_index[r["uid"]] for r in train]),
        individual_country=np.asarray([country_index[uid_country[uid]] for uid in individuals]),
        countries=countries, predictors=PREDICTORS, center=center, scale=scale,
        n_training_participants=len(individuals), n_training_trials=len(train),
        n_test_participants=len(test_uids), n_test_trials=len(test), test=[],
    )
    for uid in sorted(test_uids):
        rows = [r for r in test if r["uid"] == uid]
        c = rows[0]["country"]
        if any(r["country"] != c for r in rows):
            raise ValueError("Held-out participant has multiple countries")
        design["test"].append(dict(
            uid=uid, participant_hash=hashlib.sha256(uid.encode()).hexdigest(),
            country=c, country_id=country_index[c],
            x=(np.asarray([r["x"] for r in rows]) - center) / scale,
            y=np.asarray([r["y"] for r in rows], dtype=int)))
    # These identities avoid relying on a join's implicit row ordering.
    for row, c, i in zip(train, design["country_train"], design["individual_train"]):
        if countries[c] != row["country"] or individuals[i] != row["uid"] or countries[design["individual_country"][i]] != row["country"]:
            raise ValueError("Training country/individual index alignment failed")
    return design


def input_data(design):
    import jax.numpy as jnp
    from line_cutting.models.ordinal import InputData, Shape
    return InputData(
        predictor_values_NP=jnp.asarray(design["x_train"]),
        country_ids_N=jnp.asarray(design["country_train"]),
        individual_ids_N=jnp.asarray(design["individual_train"]),
        individual_country_ids_I=jnp.asarray(design["individual_country"]),
        random_slope_P=jnp.ones(len(PREDICTORS)),
        shape=Shape(design["n_training_trials"], len(PREDICTORS),
                    len(design["countries"]), design["n_training_participants"], 5),
        judgment_N=jnp.asarray(design["y_train"]),
    )


def observed_log_probs(eta, cuts, y):
    """Stable observed-category ordered-logistic log PMF; arrays (...,trials)."""
    import numpy as np
    from scipy.special import log_expit
    y = np.asarray(y, dtype=int)
    if (y < 0).any() or (y > 4).any():
        raise ValueError("Responses outside ordinal range")
    lower_i = np.maximum(y - 1, 0)
    upper_i = np.minimum(y, 3)
    lower = np.take(cuts, lower_i, axis=-1) - eta
    upper = np.take(cuts, upper_i, axis=-1) - eta
    gaps = np.take(cuts, upper_i, axis=-1) - np.take(cuts, lower_i, axis=-1)
    # Boundary positions use a positive dummy gap to avoid evaluating log(0).
    gaps = np.where((y > 0) & (y < 4), gaps, 1.0)
    if (gaps <= 0).any():
        raise ValueError("Unordered cutpoints")
    middle = log_expit(upper) + log_expit(-lower) + np.log(-np.expm1(-gaps))
    return np.where(y == 0, log_expit(upper), np.where(y == 4, log_expit(-lower), middle))


def integrate_person(population, person, particles, seed, draw_batch=64):
    """Integrate posterior and a new person's effects over their joint responses."""
    import numpy as np
    from scipy.special import logsumexp
    if particles < 1:
        raise ValueError("Positive integration particle count required")
    n_draws = len(population["cutpoints"])
    rng = np.random.default_rng(seed)
    c = person["country_id"]
    x, y = person["x"], person["y"]
    sums, squared_sums = [], []
    for start in range(0, n_draws, draw_batch):
        stop = min(n_draws, start + draw_batch)
        count = stop - start
        # One effect realization is shared by every trial from this person.
        delta = rng.normal(size=(count, particles)) * population["sigma_delta"][start:stop, c, None]
        slopes = (population["mu_slopes"][start:stop, c, None, :] +
                  population["sigma_slopes"][start:stop, c, None, :] *
                  rng.standard_t(SLOPE_DF, size=(count, particles, x.shape[1])))
        eta = np.einsum("drp,tp->drt", slopes, x)
        cuts = population["cutpoints"][start:stop, c, None, :] + delta[..., None]
        joint = observed_log_probs(eta, cuts, y).sum(axis=-1)
        if not np.isfinite(joint).all():
            raise ValueError("Nonfinite held-out likelihood")
        sums.append(logsumexp(joint))
        squared_sums.append(logsumexp(2 * joint))
    log_total = logsumexp(sums)
    count = n_draws * particles
    lpd = log_total - np.log(count)
    weights_ess = np.exp(2 * log_total - logsumexp(squared_sums))
    return float(lpd), float(weights_ess)


def score_new_participants(population, design, fold, subset, particles=128,
                           blocks=2, seed=20261103):
    import numpy as np
    from scipy.special import logsumexp
    results = []
    for person in design["test"]:
        values, ess = [], []
        for block in range(blocks):
            value, effective = integrate_person(
                population, person, particles,
                participant_seed(seed, fold, subset, person["uid"], block))
            values.append(value)
            ess.append(effective)
        results.append(dict(
            participant_hash=person["participant_hash"], country=person["country"],
            n_trials=len(person["y"]), log_predictive_density=float(logsumexp(values) - np.log(blocks)),
            integration_block_gap=float(max(values) - min(values)),
            min_integration_weights_ess=float(min(ess)),
            integration_block_lpd=values,
        ))
    return results
