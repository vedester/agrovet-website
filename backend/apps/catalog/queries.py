"""Read-side queries for the public storefront.

A product is public only when its product/category hierarchy is active
and it has either manually managed availability or tracked stock remaining
after active reservations.
"""
from django.db.models import (
    Count,
    F,
    IntegerField,
    OuterRef,
    Q,
    Subquery,
    Sum,
    Value,
)
from django.db.models.functions import Coalesce

from apps.inventory.models import StockReservation

from .models import Category, Product


def public_categories():
    return Category.objects.filter(is_active=True).filter(
        Q(parent__isnull=True) | Q(parent__is_active=True)
    )


def public_products():
    active_reservations = (
        StockReservation.objects.filter(
            product_id=OuterRef("pk"),
            status=StockReservation.Status.ACTIVE,
        )
        .order_by()
        .values("product_id")
        .annotate(total=Sum("quantity"))
        .values("total")
    )

    queryset = Product.objects.annotate(
        _active_reserved_quantity=Coalesce(
            Subquery(active_reservations, output_field=IntegerField()),
            Value(0),
            output_field=IntegerField(),
        )
    ).annotate(
        _available_stock=F("stock_quantity") - F("_active_reserved_quantity")
    )

    return (
        queryset.filter(is_active=True, category__is_active=True)
        .filter(
            Q(category__parent__isnull=True)
            | Q(category__parent__is_active=True)
        )
        .filter(
            Q(stock_quantity__isnull=True, is_in_stock=True)
            | Q(stock_quantity__isnull=False, _available_stock__gt=0)
        )
    )


def public_category_tree():
    """Top-level categories with `children_list` and `product_count` attached.

    Two queries in total, regardless of how many categories exist. A parent's
    count includes the products of its sub-categories.
    """
    categories = list(public_categories())
    counts = dict(
        public_products().order_by().values_list("category_id").annotate(n=Count("id"))
    )

    by_id = {category.id: category for category in categories}
    for category in categories:
        category.children_list = []
        category.product_count = counts.get(category.id, 0)

    roots = []
    for category in categories:
        if category.parent_id is None:
            roots.append(category)
        elif category.parent_id in by_id:
            by_id[category.parent_id].children_list.append(category)

    for root in roots:
        root.product_count += sum(child.product_count for child in root.children_list)
    return roots
