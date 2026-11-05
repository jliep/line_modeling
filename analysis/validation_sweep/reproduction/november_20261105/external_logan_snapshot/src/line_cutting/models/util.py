from typing import Self

import equinox as eqx
import polars as pl
from jax import Array
from jax import numpy as jnp


class NamedIndex(eqx.Module):
    id: Array
    name: pl.Series

    def __len__(self) -> int:
        return len(self.id)

    @classmethod
    def from_polars(cls, names: pl.Series) -> Self:
        unique_values = names.cast(pl.String).unique().sort()
        return cls(jnp.arange(len(unique_values)), unique_values)

    def name_to_id(self, values: pl.Series) -> pl.Series:
        return (
            self.name.to_frame("name")
            .with_row_index()
            .join(values.to_frame("name"), on="name")
            .get_column("index")
        )


def standardize_values(col: pl.Expr) -> pl.Expr:
    """
    Standardizes the values of `col` by subtracting its mean and dividing by its standard deviation.
    """
    return (col - col.mean()) / col.std()
