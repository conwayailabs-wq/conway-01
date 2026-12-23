from fastapi import APIRouter

from product.plans import product_catalog

router = APIRouter()


@router.get("/api/product/plans")
def list_product_plans():
    return product_catalog()


@router.get("/api/product/positioning")
def product_positioning():
    catalog = product_catalog()
    return {
        "headline": catalog["value_proposition"],
        "commercial_model": catalog["commercial_model"],
        "not_an_investment_product": True,
        "mainnet_enabled": False,
        "guaranteed_returns": False,
        "forbidden_paths": catalog["forbidden_paths"],
        "icp": catalog["icp"],
        "next_commercial_step": "Close 3 design partners on the Pilot plan ($149/month) without Mainnet.",
    }
