from typing import Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator


class FixtureModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class WbProduct(FixtureModel):
    nm_id: int = Field(gt=0, strict=True)
    imt_id: int = Field(gt=0, strict=True)
    title: str = Field(min_length=1)
    model_name: str | None = None
    color: str | None = None
    brand: str | None = None


class WbReview(FixtureModel):
    id: str = Field(min_length=1)
    nm_id: int | None = Field(default=None, gt=0, strict=True)
    rating: int = Field(ge=1, le=5, strict=True)
    text: str | None = None
    published_at: AwareDatetime
    photo_count: int | None = Field(default=None, ge=0, strict=True)


class WbPool(FixtureModel):
    imt_id: int = Field(gt=0, strict=True)
    pages: tuple[tuple[WbReview, ...], ...]


class WbDataset(FixtureModel):
    products: tuple[WbProduct, ...]
    pools: tuple[WbPool, ...]

    @model_validator(mode="after")
    def validate_identity(self) -> Self:
        product_ids = {p.nm_id for p in self.products}
        pool_ids = {p.imt_id for p in self.pools}
        if len(product_ids) != len(self.products) or len(pool_ids) != len(self.pools):
            raise ValueError("Duplicate product or pool identity")
        if pool_ids != {p.imt_id for p in self.products}:
            raise ValueError("Every fixture pool must match a known Card")
        owners = {p.nm_id: p.imt_id for p in self.products}
        seen: dict[str, int] = {}
        for pool in self.pools:
            for page in pool.pages:
                for review in page:
                    if review.nm_id in owners and owners[review.nm_id] != pool.imt_id:
                        raise ValueError("Review points to another known Card")
                    if seen.setdefault(review.id, pool.imt_id) != pool.imt_id:
                        raise ValueError("Review identity occurs in different pools")
        return self
