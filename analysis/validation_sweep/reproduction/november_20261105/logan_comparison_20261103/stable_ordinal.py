"""Numerically stable evaluation of the same ordered-logistic probability law."""
import jax.numpy as jnp
from jax.nn import log_sigmoid
import numpyro.distributions as dist
from numpyro.distributions import constraints


def ordered_log_probs(predictor, cutpoints):
    predictor=jnp.asarray(predictor)
    cutpoints=jnp.asarray(cutpoints)
    edges=cutpoints-predictor[...,None]
    lower,upper=edges[...,:-1],edges[...,1:]
    # Compute gaps before subtracting eta, avoiding another subtraction of
    # nearly equal large shifted values. For ordered cuts, every gap is >0.
    gaps=cutpoints[...,1:]-cutpoints[...,:-1]
    middle=log_sigmoid(upper)+log_sigmoid(-lower)+jnp.log(-jnp.expm1(-gaps))
    return jnp.concatenate([log_sigmoid(edges[...,:1]),middle,
                            log_sigmoid(-edges[...,-1:])],axis=-1)


class StableOrderedLogistic(dist.CategoricalLogits):
    """Same category probabilities, evaluated in log space before normalization."""
    arg_constraints={'logits':constraints.real_vector}

    def __init__(self,predictor,cutpoints,*,validate_args=None):
        super().__init__(logits=ordered_log_probs(predictor,cutpoints),
                         validate_args=validate_args)

    @staticmethod
    def infer_shapes(predictor,cutpoints):
        return jnp.broadcast_shapes(predictor,cutpoints[:-1]),()
