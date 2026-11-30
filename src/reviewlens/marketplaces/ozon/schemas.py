from typing import Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator


class FixtureModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class OzonProduct(FixtureModel):
    """linked_pool_id is fixture metadata, not a documented live Ozon field."""

    sku: int = Field(gt=0, strict=True)
    linked_pool_id: int = Field(gt=0, strict=True)
    title: str = Field(min_length=1)
    model_name: str | None = None
    color: str | None = None
    brand: str | None = None


class OzonReview(FixtureModel):
    id: str = Field(min_length=1)
    sku: int | None = Field(default=None, gt=0, strict=True)
    rating: int = Field(ge=1, le=5, strict=True)
    text: str | None = None
    published_at: AwareDatetime
    photo_count: int | None = Field(default=None, ge=0, strict=True)


class OzonPool(FixtureModel):
    linked_pool_id: int = Field(gt=0, strict=True)
    pages: tuple[tuple[OzonReview, ...], ...]


class OzonDataset(FixtureModel):
    products: tuple[OzonProduct, ...]
    pools: tuple[OzonPool, ...]

    @model_validator(mode="after")
    def validate_identity(self) -> Self:
        product_ids = {p.sku for p in self.products}
        pool_ids = {p.linked_pool_id for p in self.pools}
        if len(product_ids) != len(self.products) or len(pool_ids) != len(self.pools):
            raise ValueError("Duplicate product or pool identity")
        if pool_ids != {p.linked_pool_id for p in self.products}:
            raise ValueError("Every fixture pool must match a known Card")
        owners = {p.sku: p.linked_pool_id for p in self.products}
        seen: dict[str, int] = {}
        for pool in self.pools:
            for page in pool.pages:
                for review in page:
                    if review.sku in owners and owners[review.sku] != pool.linked_pool_id:
                        raise ValueError("Review points to another known Card")
                    if seen.setdefault(review.id, pool.linked_pool_id) != pool.linked_pool_id:
                        raise ValueError("Review identity occurs in different pools")
        return self
