import typing
from dataclasses import replace

import equinox as eqx
import numpyro as npr
import numpyro.distributions as dist
import polars as pl
from jax import numpy as jnp
from jaxtyping import Array, ArrayLike
from numpyro.distributions import Distribution
from numpyro.infer.reparam import LocScaleReparam

from .util import NamedIndex


def sample(
    name: str,
    fn: Distribution,
    obs: Array | None = None,
    **kwargs: dict[str, typing.Any],
) -> Array:
    """Wraps `numpyro.sample` to have better type-hinting behavior"""
    return typing.cast(Array, npr.sample(name, fn, obs=obs, **kwargs))  # ty:ignore[invalid-argument-type]


def deterministic(
    name: str,
    arr: Array | ArrayLike,
    **kwargs: dict[str, typing.Any],
) -> Array:
    """Wraps `numpyro.deterministic` to have better type-hinting behavior"""
    return typing.cast(Array, npr.deterministic(name, arr, **kwargs))


# Number of ordinal response categories. The pilot pipeline maps raw slider
# answers onto 0..4 (`analysis.io.read_pilot_data_in_model_format`).
N_RESPONSE_LEVELS = 5


class Shape(typing.NamedTuple):
    N: int
    P: int
    C: int
    I: int
    K: int


class InputData(eqx.Module):
    """
    Numerical inputs passed to JIT-compiled model code. Contains only JAX
    arrays and an integer `Shape` — no strings — so that changes to label
    metadata (stimulus names, participant uids, etc.) do not invalidate the
    JAX trace cache.

    Shapes:
    N: the number of observations
    P: the total number of predictors
    C: the number of countries
    I: the number of individual participants
    K: the number of ordinal response categories

    `K` is carried here rather than passed to the model separately so that it
    survives `without_judgments()`, which the predictive passes rely on.

    `random_slope_P` is 1.0 for predictors whose slope varies between
    individuals and 0.0 for those fixed at their country mean (see
    `build_inputs`).
    """

    predictor_values_NP: Array
    country_ids_N: Array
    individual_ids_N: Array
    individual_country_ids_I: Array
    random_slope_P: Array
    shape: Shape
    judgment_N: Array | None = None

    def without_judgments(self) -> typing.Self:
        return replace(self, judgment_N=None)


class InputMetadata(eqx.Module):
    """Label metadata for an `InputData`. Kept separate from the numerical
    arrays so it never enters JIT-compiled code paths."""

    country_C: NamedIndex
    individual_I: NamedIndex
    predictor_names: list[str]
    # One id per row of `InputData`, in row order. Saved as the `obs`
    # coordinate so downstream code can join model output back to the trials
    # it was fit on by identity instead of replaying the same filter chain.
    obs_ids_N: pl.Series


def build_inputs(
    df: pl.DataFrame,
    predictor_names: list[str],
    judgment_col: str | None = None,
    obs_id_col: str = "trial_id",
    fixed_predictors: typing.Collection[str] = (),
) -> tuple[InputData, InputMetadata]:
    """`Shape.K` is taken from `N_RESPONSE_LEVELS` rather than read off the
    judgment column: a category nobody happened to use would silently shorten
    the cutpoint vector.

    `obs_id_col` must be unique per row; it becomes the `obs` coordinate.

    `fixed_predictors` get no between-individual variation in their slope. Any
    predictor that is constant within a participant (an individual difference,
    or its interaction with a stimulus factor) belongs here: a per-person slope
    on it is not identified, since it is collinear with that person's intercept
    (or with their slope on the stimulus factor)."""
    unknown = set(fixed_predictors) - set(predictor_names)
    assert not unknown, f"fixed predictors {unknown} are not in `predictor_names`"
    obs_ids_N = df[obs_id_col]
    assert obs_ids_N.n_unique() == len(df), f"`{obs_id_col}` is not unique per row"
    predictor_values_NP = df.select(*predictor_names).to_jax()
    country_C = NamedIndex.from_polars(df["country"])
    individual_I = NamedIndex.from_polars(df["participant_uid"])
    individual_country_names = (
        df.group_by("participant_uid").first().sort("participant_uid")["country"]
    )
    individual_country_ids_I = country_C.name_to_id(individual_country_names).to_jax()

    data = InputData(
        predictor_values_NP=predictor_values_NP,
        country_ids_N=country_C.name_to_id(df["country"]).to_jax(),
        individual_ids_N=individual_I.name_to_id(df["participant_uid"]).to_jax(),
        individual_country_ids_I=individual_country_ids_I,
        random_slope_P=jnp.array(
            [0.0 if p in fixed_predictors else 1.0 for p in predictor_names]
        ),
        shape=Shape(
            N=len(predictor_values_NP),
            P=len(predictor_names),
            C=len(country_C),
            I=len(individual_I),
            K=N_RESPONSE_LEVELS,
        ),
        judgment_N=None if judgment_col is None else df[judgment_col].to_jax(),
    )
    metadata = InputMetadata(
        country_C=country_C,
        individual_I=individual_I,
        predictor_names=predictor_names,
        obs_ids_N=obs_ids_N,
    )
    return data, metadata


# Degrees of freedom for the individual-level slope distribution. Fixed rather
# than estimated, which is poorly identified here. The Student-t is used instead
# of a Normal so that extreme individuals are not shrunk all the way back toward
# their country mean — the Normal's thin tails would blur together a population
# that is really a mixture of people who do and do not weight a predictor.
#
# ν is a compromise between that robustness and sampler geometry. With only ~13
# trials per person, participants who answer solely at the scale extremes have
# near-separable data, and heavy tails let their slopes drift to 20-30 logits
# where NUTS diverges (pilot_2026_07_02: ~3% divergent draws at ν=4, ~0.8% at
# ν=7, none at ν=14 or ν=30; halving the step size did not help, so it is the
# tails and not tuning). Population-level estimates were stable across all of
# these; only the between-person scales rise as the tails lighten. Revisit if a
# later design gives more trials per person.
SLOPE_DF = 14.0


def hierarchical_judgment_model(data: InputData, slope_df: float = SLOPE_DF):
    """
    Hierarchical ordinal model with per-individual intercepts and slopes.

    Countries are modeled as separate populations: each has its own cutpoints,
    intercept scale, and slope mean/scale. Individuals are drawn from their own
    country's population — intercepts Normal, slopes Student-t (see `SLOPE_DF`,
    which `slope_df` overrides for sensitivity checks). Both are non-centered,
    since with few trials per person the centered parametrization funnels badly.

    Observations are in long (N,) form, so the design may be unbalanced: people
    need not see the same stimuli, or the same number of them.
    """
    N, I, P, C = data.shape.N, data.shape.I, data.shape.P, data.shape.C
    L = data.shape.K - 1

    with npr.plate("country", C):
        cutpoints_CL = sample(
            "cutpoints",
            dist.TransformedDistribution(
                dist.Normal(0, 1).expand((L,)),
                dist.transforms.OrderedTransform(),
            ),
        )
        sigma_delta_C = sample("sigma_delta", dist.HalfNormal(2.0))
        mu_slopes_CP = sample("mu_slopes", dist.Normal(0, 2).expand((P,)).to_event(1))
        sigma_slopes_CP = sample(
            "sigma_slopes", dist.HalfNormal(1.0).expand((P,)).to_event(1)
        )

    c_I = data.individual_country_ids_I
    # Fixed predictors get a zero scale, so every individual's slope equals the
    # country mean. Their `sigma_slopes` entries are then never used by the
    # likelihood and their draws are just the prior.
    effective_sigma_slopes_CP = sigma_slopes_CP * data.random_slope_P

    with (
        npr.plate("individual", I),
        npr.handlers.reparam(
            config={
                "delta": LocScaleReparam(centered=0),
                "slopes": LocScaleReparam(centered=0, shape_params=("df",)),
            }
        ),
    ):
        delta_I = sample("delta", dist.Normal(0, sigma_delta_C[c_I]))
        slopes_IP = sample(
            "slopes",
            dist.StudentT(
                slope_df, mu_slopes_CP[c_I], effective_sigma_slopes_CP[c_I]
            ).to_event(1),
        )

    i_N = data.individual_ids_N
    eta_N = jnp.sum(slopes_IP[i_N] * data.predictor_values_NP, axis=-1)
    # Shifting the whole cutpoint vector makes the individual intercept capture
    # response-scale use rather than acting as another slope.
    cutpoints_NL = cutpoints_CL[data.country_ids_N] + delta_I[i_N][..., None]

    with npr.plate("obs", N):
        sample(
            "judgment",
            dist.OrderedLogistic(eta_N, cutpoints_NL),
            obs=data.judgment_N,
        )


# ArviZ dimension names for every site the model produces. Kept here because the
# `*_decentered` entries are generated by the `LocScaleReparam` handlers above,
# so nothing outside this module can know they exist — and a missing entry
# degrades silently to `cutpoints_dim_0`-style labels.
MODEL_DIMS: dict[str, list[str]] = {
    "judgment": ["obs"],
    # `constant_data`: the inputs the model was fit on, saved alongside the
    # draws so the output is self-describing (see `pipeline.to_inference_data`).
    "predictor_values": ["obs", "predictor"],
    "country_id": ["obs"],
    "individual_id": ["obs"],
    "individual_country_id": ["individual"],
    "random_slope": ["predictor"],
    "cutpoints": ["country", "cutpoint_dim"],
    "sigma_delta": ["country"],
    "mu_slopes": ["country", "predictor"],
    "sigma_slopes": ["country", "predictor"],
    "delta_decentered": ["individual"],
    "delta": ["individual"],
    "slopes_decentered": ["individual", "predictor"],
    "slopes": ["individual", "predictor"],
}

# Population-level sites — the ones worth a trace plot. The per-individual sites
# would need one panel each; `MCMC.print_summary()` covers their r_hat.
POPULATION_SITES = ["cutpoints", "sigma_delta", "mu_slopes", "sigma_slopes"]
