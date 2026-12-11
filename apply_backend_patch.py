from pathlib import Path
from datetime import datetime
import shutil

ROOT = Path(__file__).resolve().parent

SERVICE = ROOT / "backend/apps/orders/services.py"
SERIALIZERS = ROOT / "backend/apps/orders/serializers.py"
TESTS = ROOT / "backend/apps/orders/tests/test_staff_api.py"

files = {
    SERVICE: SERVICE.read_text(encoding="utf-8"),
    SERIALIZERS: SERIALIZERS.read_text(encoding="utf-8"),
    TESTS: TESTS.read_text(encoding="utf-8"),
}

# 1. Add the payment guard before transition side effects.
service_old = '''    now = timezone.now()

    # Legacy/manual orders still require the seller to provide a delivery
'''
service_new = '''    # M-Pesa payments collected at handover must be verified before
    # an order can be marked complete.
    if (
        to_status == Order.Status.COMPLETED
        and order.payment_method == Order.PaymentMethod.MPESA
        and order.payment_timing == Order.PaymentTiming.ON_DELIVERY
        and order.payment_status != Order.PaymentStatus.PAID
    ):
        raise ValidationError(
            "Verify the M-Pesa payment before completing this order."
        )

    now = timezone.now()

    # Legacy/manual orders still require the seller to provide a delivery
'''

if files[SERVICE].count(service_old) != 1:
    raise SystemExit("Service insertion point is not unique. No files changed.")

# 2. Add a safe reconciliation capability flag.
serializer_old = '''class StaffOrderPaymentAttemptSerializer(serializers.ModelSerializer):
    status_label = serializers.CharField(
        source="get_status_display",
        read_only=True,
    )

    class Meta:
        model = Payment
        fields = (
            "id",
            "amount",
            "phone_number",
            "status",
            "status_label",
            "mpesa_receipt_number",
            "created_at",
        )
        read_only_fields = fields
'''

serializer_new = '''class StaffOrderPaymentAttemptSerializer(serializers.ModelSerializer):
    status_label = serializers.CharField(
        source="get_status_display",
        read_only=True,
    )
    can_reconcile = serializers.SerializerMethodField()

    def get_can_reconcile(self, obj):
        return bool(obj.checkout_request_id)

    class Meta:
        model = Payment
        fields = (
            "id",
            "amount",
            "phone_number",
            "status",
            "status_label",
            "mpesa_receipt_number",
            "created_at",
            "can_reconcile",
        )
        read_only_fields = fields
'''

if files[SERIALIZERS].count(serializer_old) != 1:
    raise SystemExit("Payment serializer block is not unique. No files changed.")

# 3. Add fulfilment_method only inside StaffOrderDetailSerializer.
serializer_text = files[SERIALIZERS]
detail_start = serializer_text.find(
    "class StaffOrderDetailSerializer("
)

if detail_start == -1:
    raise SystemExit("StaffOrderDetailSerializer not found. No files changed.")

next_class = serializer_text.find("\nclass ", detail_start + 1)
if next_class == -1:
    next_class = len(serializer_text)

detail_block = serializer_text[detail_start:next_class]

detail_old = '''            "delivery_address",
            "delivery_instructions",
            "status",
'''
detail_new = '''            "delivery_address",
            "delivery_instructions",
            "fulfilment_method",
            "status",
'''

if detail_block.count(detail_old) != 1:
    raise SystemExit(
        "Detail serializer field insertion point is not unique. No files changed."
    )

# 4. Add regression tests after the delivery-payment fixture.
test_anchor = '''    return order, item


def test_staff_can_request_mpesa_payment_after_delivery(
'''

test_insert = '''    return order, item


def test_unpaid_on_delivery_mpesa_order_cannot_be_completed(
    staff_client, customer, product
):
    order, _ = make_delivery_payment_order(customer, product)

    response = staff_client.post(
        f"{ORDERS_URL}{order.id}/transition/",
        {"to_status": Order.Status.COMPLETED},
        format="json",
    )

    assert response.status_code == 400, response.data

    order.refresh_from_db()
    assert order.status == Order.Status.DELIVERED
    assert order.payment_status == Order.PaymentStatus.UNPAID
    assert order.completed_at is None
    assert not OrderStatusHistory.objects.filter(order=order).exists()


def test_paid_on_delivery_mpesa_order_can_be_completed(
    staff_client, customer, product
):
    order, _ = make_delivery_payment_order(customer, product)
    order.payment_status = Order.PaymentStatus.PAID
    order.save(update_fields=["payment_status"])

    response = staff_client.post(
        f"{ORDERS_URL}{order.id}/transition/",
        {"to_status": Order.Status.COMPLETED},
        format="json",
    )

    assert response.status_code == 200, response.data

    order.refresh_from_db()
    assert order.status == Order.Status.COMPLETED
    assert order.payment_status == Order.PaymentStatus.PAID
    assert order.completed_at is not None
    assert OrderStatusHistory.objects.filter(
        order=order,
        from_status=Order.Status.DELIVERED,
        to_status=Order.Status.COMPLETED,
    ).exists()


def test_staff_can_request_mpesa_payment_after_delivery(
'''

if files[TESTS].count(test_anchor) != 1:
    raise SystemExit(
        "Test insertion point is not unique. No files changed."
    )

# Construct every change in memory first.
updated_service = files[SERVICE].replace(service_old, service_new, 1)
updated_serializers = serializer_text.replace(serializer_old, serializer_new, 1)

detail_start = updated_serializers.find(
    "class StaffOrderDetailSerializer("
)
next_class = updated_serializers.find("\nclass ", detail_start + 1)
if next_class == -1:
    next_class = len(updated_serializers)

updated_detail = updated_serializers[detail_start:next_class].replace(
    detail_old, detail_new, 1
)
updated_serializers = (
    updated_serializers[:detail_start]
    + updated_detail
    + updated_serializers[next_class:]
)

updated_tests = files[TESTS].replace(test_anchor, test_insert, 1)

# Final validation before touching files.
assert updated_service.count(
    "Verify the M-Pesa payment before completing this order."
) == 1
assert updated_serializers.count('"can_reconcile"') == 1
assert updated_detail.count('"fulfilment_method"') == 1
assert updated_tests.count(
    "def test_unpaid_on_delivery_mpesa_order_cannot_be_completed"
) == 1
assert updated_tests.count(
    "def test_paid_on_delivery_mpesa_order_can_be_completed"
) == 1

updated = {
    SERVICE: updated_service,
    SERIALIZERS: updated_serializers,
    TESTS: updated_tests,
}

backup_dir = (
    ROOT / "backend/.patch-backups"
    / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
)
backup_dir.mkdir(parents=True, exist_ok=False)

for path in updated:
    shutil.copy2(path, backup_dir / path.name)

try:
    for path, content in updated.items():
        path.write_text(content, encoding="utf-8")
except Exception:
    for path in updated:
        shutil.copy2(backup_dir / path.name, path)
    raise

print("Backend patch applied successfully.")
print(f"Backups saved in: {backup_dir}")
for path in updated:
    print(f"Updated: {path.relative_to(ROOT)}")
