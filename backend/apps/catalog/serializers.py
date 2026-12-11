# backend/apps/catalog/serializers.py
from rest_framework import serializers

from .models import Category, Product, ProductImage


class CategoryBriefSerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ("name", "slug")


class CategoryWithParentSerializer(serializers.ModelSerializer):
    parent = CategoryBriefSerializer(read_only=True)

    class Meta:
        model = Category
        fields = ("name", "slug", "parent")


class CategoryTreeSerializer(serializers.ModelSerializer):
    product_count = serializers.IntegerField(read_only=True)
    children = serializers.SerializerMethodField()

    class Meta:
        model = Category
        fields = ("id", "name", "slug", "description", "image", "product_count", "children")

    def get_children(self, obj):
        children = getattr(obj, "children_list", [])
        return CategoryTreeSerializer(children, many=True, context=self.context).data


class ProductImageSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductImage
        fields = ("id", "image", "alt_text")


class ProductListSerializer(serializers.ModelSerializer):
    """Compact card for lists. Never exposes exact stock or internal flags."""

    category = CategoryBriefSerializer(read_only=True)
    cover_image = serializers.SerializerMethodField()
    is_in_stock = serializers.SerializerMethodField()
    purchasable = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = (
            "id",
            "name",
            "slug",
            "sku",
            "brand",
            "pack_size",
            "price",
            "is_in_stock",
            "purchasable",
            "requires_advice",
            "is_featured",
            "category",
            "cover_image",
        )

    def get_is_in_stock(self, obj):
        if obj.stock_quantity is None:
            return obj.is_in_stock

        available_stock = getattr(obj, "_available_stock", None)
        if available_stock is not None:
            return available_stock > 0

        # Safe fallback for serializer use outside public_products().
        return obj.stock_quantity > 0

    def get_purchasable(self, obj):
        # Online checkout requires numerical stock tracking.
        if obj.stock_quantity is None:
            return False

        available_stock = getattr(obj, "_available_stock", None)
        if available_stock is not None:
            return available_stock > 0

        return obj.stock_quantity > 0

    def get_cover_image(self, obj):
        cover = obj.cover_image
        if cover is None:
            return None
        return ProductImageSerializer(cover, context=self.context).data


class ProductDetailSerializer(ProductListSerializer):
    category = CategoryWithParentSerializer(read_only=True)
    images = ProductImageSerializer(many=True, read_only=True)

    class Meta(ProductListSerializer.Meta):
        fields = (*ProductListSerializer.Meta.fields, "description", "images")
