from datetime import datetime
from pathlib import Path
import shutil

path = Path("apps/orders/payment_views.py")
source = path.read_text()

old = '''    payment_id = None

    with transaction.atomic():
'''

new = '''    payment_id = None
    skip_reconciliation = False

    with transaction.atomic():
'''

old_late = '''        if (
            locked_payment.status == Payment.Status.FAILED
            and event.callback_result_code == "0"
            and not locked_payment.callback_result_code
        ):
            logger.critical(
                "Late successful M-Pesa callback received for failed "
                "payment %s on order %s. Evidence is retained for "
                "manual resolution.",
                locked_payment.pk,
                locked_payment.order_id,
            )
            return

'''

new_late = '''        if (
            locked_payment.status == Payment.Status.FAILED
            and event.callback_result_code == "0"
        ):
            logger.critical(
                "Late successful M-Pesa callback received for failed "
                "payment %s on order %s. Evidence is retained for "
                "manual resolution; automatic reconciliation is skipped.",
                locked_payment.pk,
                locked_payment.order_id,
            )
            skip_reconciliation = True

'''

old_reconcile = '''    if payment_id is not None:
        reconcile_payment_attempt(payment_id)
'''

new_reconcile = '''    if payment_id is not None and not skip_reconciliation:
        reconcile_payment_attempt(payment_id)
'''

for label, old_text, new_text in [
    ("processor initialization", old, new),
    ("late callback branch", old_late, new_late),
    ("reconciliation guard", old_reconcile, new_reconcile),
]:
    count = source.count(old_text)
    if count != 1:
        raise SystemExit(
            f"ABORT: expected exactly one {label} anchor; found {count}."
        )
    source = source.replace(old_text, new_text, 1)

backup_dir = Path(".patch-backups") / (
    "late-callback-evidence-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f")
)
backup_dir.mkdir(parents=True)
shutil.copy2(path, backup_dir / path.name)

try:
    path.write_text(source)
    compile(source, str(path), "exec")
except Exception:
    shutil.copy2(backup_dir / path.name, path)
    raise

print("Late callback evidence correction applied.")
print(f"Backup: {backup_dir / path.name}")
