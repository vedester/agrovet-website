"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";

type OrderItem = {
  id: number;
  product_name: string;
  sku: string;
  pack_size: string;
  quantity: number;
  unit_price: string;
  line_total: string;
};

type CustomerOrder = {
  reference: string;
  customer_name: string;
  customer_email: string;
  customer_phone: string;
  delivery_address: string;
  delivery_instructions: string;
  status: string;
  status_label: string;
  payment_method: string;
  payment_method_label: string;
  payment_timing: string;
  payment_status: string;
  payment_status_label: string;
  subtotal: string;
  delivery_fee: string;
  delivery_fee_confirmed: boolean;
  total_amount: string;
  items: OrderItem[];
  created_at: string;
  updated_at: string;
  fulfilment_method: string;
  delivery_zone_name: string;
  delivery_location_name: string;
  delivery_speed: string;
  delivery_speed_label: string;
  estimated_delivery_start: string | null;
  estimated_delivery_end: string | null;
  delivery_events: CustomerDeliveryEvent[];
};

type CustomerDeliveryEvent = {
  event_type: string;
  event_type_label: string;
  message: string;
  estimated_delivery_start: string | null;
  estimated_delivery_end: string | null;
  created_at: string;
};

type ApiMessage = {
  detail?: string;
  payment_status?: string;
  payment_attempt_status?: string;
};

function formatKes(value: string | number): string {
  const amount = Number(value);

  if (!Number.isFinite(amount)) {
    return "KES —";
  }

  return new Intl.NumberFormat("en-KE", {
    style: "currency",
    currency: "KES",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(amount);
}

function formatDate(value: string): string {
  const date = new Date(value);

  if (Number.isNaN(date.getTime())) {
    return "Date unavailable";
  }

  return new Intl.DateTimeFormat("en-KE", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date);
}

function formatDeliveryDate(value: string | null): string {
  if (!value) return "";

  const date = new Date(`${value}T00:00:00`);

  if (Number.isNaN(date.getTime())) {
    return "Date unavailable";
  }

  return new Intl.DateTimeFormat("en-KE", {
    dateStyle: "medium",
  }).format(date);
}

async function readPayload(response: Response): Promise<unknown> {
  return response.json().catch(() => null);
}

function getApiMessage(payload: unknown): string {
  if (
    payload &&
    typeof payload === "object" &&
    "detail" in payload &&
    typeof payload.detail === "string"
  ) {
    return payload.detail;
  }

  return "We could not complete that request. Please try again.";
}

export default function OrderConfirmationClient({
  reference,
}: {
  reference: string;
}) {
  const [order, setOrder] = useState<CustomerOrder | null>(null);
  const [loading, setLoading] = useState(true);
  const [pageError, setPageError] = useState("");
  const [actionMessage, setActionMessage] = useState("");
  const [actionError, setActionError] = useState("");
  const [phoneNumber, setPhoneNumber] = useState("");
  const [actionBusy, setActionBusy] = useState(false);

  const loadOrder = useCallback(async () => {
    const response = await fetch(
      `/api/shop/orders/${encodeURIComponent(reference)}`,
      {
        method: "GET",
        headers: { Accept: "application/json" },
        cache: "no-store",
      },
    );

    const payload: unknown = await readPayload(response);

    if (!response.ok) {
      throw new Error(getApiMessage(payload));
    }

    if (
      !payload ||
      typeof payload !== "object" ||
      !("reference" in payload) ||
      typeof payload.reference !== "string" ||
      !("items" in payload) ||
      !Array.isArray(payload.items)
    ) {
      throw new Error("The order details response was invalid.");
    }

    const result = payload as CustomerOrder;

    setOrder(result);
    setPhoneNumber((current) => current || result.customer_phone || "");
    setPageError("");
  }, [reference]);

  useEffect(() => {
    let active = true;

    async function load() {
      try {
        await loadOrder();
      } catch (cause) {
        if (active) {
          setPageError(
            cause instanceof Error
              ? cause.message
              : "We could not load your order.",
          );
        }
      } finally {
        if (active) {
          setLoading(false);
        }
      }
    }

    void load();

    return () => {
      active = false;
    };
  }, [loadOrder]);

  async function initiateMpesaPayment() {
    if (!order || actionBusy) return;

    if (!phoneNumber.trim()) {
      setActionError("Enter the M-Pesa phone number to receive the payment prompt.");
      return;
    }

    setActionBusy(true);
    setActionError("");
    setActionMessage("");

    try {
      const response = await fetch(
        `/api/shop/orders/${encodeURIComponent(reference)}/mpesa`,
        {
          method: "POST",
          headers: {
            Accept: "application/json",
            "Content-Type": "application/json",
          },
          body: JSON.stringify({
            phone_number: phoneNumber.trim(),
          }),
        },
      );

      const payload = await readPayload(response);

      if (!response.ok) {
        throw new Error(getApiMessage(payload));
      }

      const result = payload as ApiMessage;

      setActionMessage(
        result.detail ||
          "The M-Pesa request was submitted. Check your phone and enter your PIN if prompted. Payment is not yet confirmed.",
      );

      await loadOrder();
    } catch (cause) {
      setActionError(
        cause instanceof Error
          ? cause.message
          : "We could not submit the M-Pesa request. Check your order status before trying again.",
      );

      try {
        await loadOrder();
      } catch {
        // Preserve the original payment request error.
      }
    } finally {
      setActionBusy(false);
    }
  }

  async function reconcileMpesaPayment() {
    if (!order || actionBusy) return;

    setActionBusy(true);
    setActionError("");
    setActionMessage("");

    try {
      const response = await fetch(
        `/api/shop/orders/${encodeURIComponent(reference)}/mpesa/reconcile`,
        {
          method: "POST",
          headers: { Accept: "application/json" },
        },
      );

      const payload = await readPayload(response);
      const result = (payload || {}) as ApiMessage;

      if (!response.ok && response.status !== 409) {
        throw new Error(getApiMessage(payload));
      }

      setActionMessage(
        result.detail ||
          "The payment status check has completed. Refresh the order details.",
      );

      await loadOrder();
    } catch (cause) {
      setActionError(
        cause instanceof Error
          ? cause.message
          : "We could not check the payment status. Please try again shortly.",
      );

      try {
        await loadOrder();
      } catch {
        // Preserve the reconciliation error.
      }
    } finally {
      setActionBusy(false);
    }
  }

  if (loading) {
    return (
      <main className="min-h-[65vh] bg-cream px-5 py-16">
        <div className="mx-auto max-w-3xl rounded-card border border-line bg-white p-10 text-center">
          <p className="text-sm text-ink-soft">Loading your order details…</p>
        </div>
      </main>
    );
  }

  if (pageError || !order) {
    return (
      <main className="min-h-[65vh] bg-cream px-5 py-16">
        <div className="mx-auto max-w-2xl rounded-card border border-line bg-white p-8 text-center shadow-soft">
          <h1 className="font-display text-2xl font-semibold text-brand-900">
            We could not load your order
          </h1>
          <p role="alert" className="mt-3 text-sm leading-6 text-ink-soft">
            {pageError || "The order details are unavailable."}
          </p>
          <p className="mt-3 text-xs leading-5 text-ink-soft">
            Keep your order reference and contact the shop if you need help.
          </p>
          <Link
            href="/products"
            className="mt-6 inline-flex min-h-12 items-center justify-center rounded-pill bg-brand-800 px-6 py-3 text-sm font-bold text-white hover:bg-brand-700"
          >
            Continue shopping
          </Link>
        </div>
      </main>
    );
  }

  const isPaid = order.payment_status === "paid";
  const isPending = order.payment_status === "pending";
  const isUpfront = order.payment_timing === "upfront";
  const canInitiatePayment =
    isUpfront &&
    order.payment_method === "mpesa" &&
    order.status === "pending_confirmation" &&
    order.delivery_fee_confirmed &&
    (order.payment_status === "unpaid" ||
      order.payment_status === "failed");
  const canReconcilePayment =
    isUpfront &&
    order.payment_method === "mpesa" &&
    isPending;

  return (
    <main className="min-h-[65vh] bg-cream px-5 py-10 sm:py-16">
      <div className="mx-auto max-w-3xl space-y-6">
        <section className="rounded-card border border-line bg-white px-6 py-9 text-center shadow-soft sm:px-10">
          <div
            className={`mx-auto flex size-16 items-center justify-center rounded-full text-3xl ${
              isPaid
                ? "bg-brand-50 text-brand-800"
                : "bg-amber-50 text-amber-800"
            }`}
          >
            {isPaid ? "✓" : "✓"}
          </div>

          <p className="mt-6 text-xs font-bold tracking-[0.16em] text-brand-700 uppercase">
            Order submitted
          </p>

          <h1 className="mt-3 font-display text-3xl font-semibold text-brand-900 sm:text-4xl">
            Thank you, {order.customer_name}
          </h1>

          <p className="mx-auto mt-4 max-w-xl text-sm leading-7 text-ink-soft">
            Your order has been received. Keep the reference below for
            enquiries and follow-up.
          </p>

          <div className="mt-7 rounded-xl border border-line bg-sand/50 p-5">
            <p className="text-xs font-bold tracking-wide text-ink-soft uppercase">
              Order reference
            </p>
            <p className="mt-2 break-all font-mono text-xl font-bold tracking-wide text-brand-900">
              {order.reference}
            </p>
            <p className="mt-2 text-xs text-ink-soft">
              Submitted {formatDate(order.created_at)}
            </p>
          </div>
        </section>

        <section className="rounded-card border border-line bg-white p-5 shadow-soft sm:p-7">
          <h2 className="font-display text-xl font-semibold text-brand-900">
            Order status
          </h2>

          <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-4">
            <p className="text-sm font-semibold text-amber-900">
              {order.status_label}
            </p>
            <p className="mt-1 text-sm leading-6 text-amber-800">
              {order.status === "pending_confirmation"
                ? "Stock for this order has been reserved. The shop will review and accept your order, then confirm fulfilment arrangements."
                : "This is the latest order status recorded by the shop."}
            </p>
          </div>

          <div className="mt-5 grid gap-4 text-sm sm:grid-cols-2">
            <div>
              <p className="text-xs font-semibold uppercase tracking-wide text-ink-soft">
                Fulfilment
              </p>
              <p className="mt-1 font-semibold text-brand-900">
                {order.fulfilment_method === "delivery"
                  ? "Delivery"
                  : "Collection"}
              </p>
              {order.fulfilment_method === "delivery" && (
                <>
                  <p className="mt-1 text-ink-soft">
                    {order.delivery_zone_name}
                    {order.delivery_location_name
                      ? ` · ${order.delivery_location_name}`
                      : ""}
                  </p>
                  <p className="mt-1 text-ink-soft">
                    {order.delivery_address}
                  </p>
                </>
              )}
            </div>

            <div>
              <p className="text-xs font-semibold uppercase tracking-wide text-ink-soft">
                Payment
              </p>
              <p className="mt-1 font-semibold text-brand-900">
                {order.payment_method_label}
              </p>
              <p className="mt-1 text-ink-soft">
                {order.payment_timing === "upfront"
                  ? "Payment before fulfilment"
                  : "Payment on delivery"}
              </p>
              <p className="mt-1 text-ink-soft">
                Status: {order.payment_status_label}
              </p>
            </div>
          </div>
        </section>

        <section className="rounded-card border border-line bg-white p-5 shadow-soft sm:p-7">
          <h2 className="font-display text-xl font-semibold text-brand-900">
            Delivery tracking
          </h2>

          <div className="mt-4 grid gap-4 rounded-xl border border-line bg-sand/50 p-4 sm:grid-cols-2">
            <div>
              <p className="text-xs font-semibold uppercase tracking-wide text-ink-soft">
                Fulfilment method
              </p>
              <p className="mt-1 font-semibold text-brand-900">
                {order.fulfilment_method === "delivery"
                  ? "Delivery"
                  : "Collection"}
              </p>
            </div>

            {order.fulfilment_method === "delivery" && (
              <div>
                <p className="text-xs font-semibold uppercase tracking-wide text-ink-soft">
                  Delivery speed
                </p>
                <p className="mt-1 font-semibold text-brand-900">
                  {order.delivery_speed_label || "To be confirmed"}
                </p>
              </div>
            )}

            <div className="sm:col-span-2">
              <p className="text-xs font-semibold uppercase tracking-wide text-ink-soft">
                {order.fulfilment_method === "delivery"
                  ? "Estimated arrival"
                  : "Estimated collection readiness"}
              </p>

              {order.estimated_delivery_start &&
              order.estimated_delivery_end ? (
                <p className="mt-1 font-semibold text-brand-900">
                  {formatDeliveryDate(order.estimated_delivery_start)}
                  {order.estimated_delivery_start !==
                    order.estimated_delivery_end &&
                    ` – ${formatDeliveryDate(order.estimated_delivery_end)}`}
                </p>
              ) : order.estimated_delivery_start ? (
                <p className="mt-1 font-semibold text-brand-900">
                  {formatDeliveryDate(order.estimated_delivery_start)}
                </p>
              ) : (
                <p className="mt-1 text-sm leading-6 text-ink-soft">
                  The shop will update your estimated arrival once fulfilment
                  arrangements have been confirmed.
                </p>
              )}
            </div>
          </div>

          <div className="mt-6">
            <h3 className="text-sm font-semibold text-brand-900">
              Progress updates
            </h3>

            {order.delivery_events.length > 0 ? (
              <ol className="mt-4 space-y-4">
                {order.delivery_events.map((event, index) => (
                  <li
                    key={`${event.event_type}-${event.created_at}-${index}`}
                    className="relative border-l-2 border-brand-200 pb-1 pl-5 last:border-transparent"
                  >
                    <span className="absolute -left-[7px] top-1 size-3 rounded-full border-2 border-white bg-brand-700" />

                    <p className="text-sm font-semibold text-brand-900">
                      {event.event_type_label}
                    </p>

                    <p className="mt-1 text-sm leading-6 text-ink-soft">
                      {event.message}
                    </p>

                    <p className="mt-2 text-xs text-ink-soft">
                      {formatDate(event.created_at)}
                    </p>

                    {(event.estimated_delivery_start ||
                      event.estimated_delivery_end) && (
                      <p className="mt-2 text-xs font-medium text-brand-800">
                        Updated estimate:{" "}
                        {formatDeliveryDate(event.estimated_delivery_start)}
                        {event.estimated_delivery_end &&
                          event.estimated_delivery_end !==
                            event.estimated_delivery_start &&
                          ` – ${formatDeliveryDate(event.estimated_delivery_end)}`}
                      </p>
                    )}
                  </li>
                ))}
              </ol>
            ) : (
              <p className="mt-3 rounded-xl border border-line p-4 text-sm leading-6 text-ink-soft">
                No delivery progress updates have been recorded yet. Your
                updates will appear here as the shop processes your order.
              </p>
            )}
          </div>
        </section>

        <section className="rounded-card border border-line bg-white p-5 shadow-soft sm:p-7">
          <h2 className="font-display text-xl font-semibold text-brand-900">
            Order items
          </h2>

          <div className="mt-5 divide-y divide-line">
            {order.items.map((item) => (
              <div
                key={item.id}
                className="flex items-start justify-between gap-4 py-4 first:pt-0 last:pb-0"
              >
                <div className="min-w-0">
                  <p className="text-sm font-semibold text-brand-900">
                    {item.product_name}
                  </p>
                  <p className="mt-1 text-xs text-ink-soft">
                    {item.pack_size ? `${item.pack_size} · ` : ""}
                    Qty {item.quantity}
                  </p>
                  {item.sku && (
                    <p className="mt-1 text-xs text-ink-soft">
                      SKU: {item.sku}
                    </p>
                  )}
                  <p className="mt-1 text-xs text-ink-soft">
                    {formatKes(item.unit_price)} each
                  </p>
                </div>
                <p className="shrink-0 text-sm font-semibold text-brand-900">
                  {formatKes(item.line_total)}
                </p>
              </div>
            ))}
          </div>

          <div className="mt-5 space-y-3 border-t border-line pt-5 text-sm">
            <div className="flex justify-between gap-4">
              <span className="text-ink-soft">Subtotal</span>
              <strong className="text-brand-900">
                {formatKes(order.subtotal)}
              </strong>
            </div>
            <div className="flex justify-between gap-4">
              <span className="text-ink-soft">Delivery fee</span>
              <strong className="text-brand-900">
                {formatKes(order.delivery_fee)}
              </strong>
            </div>
            <div className="flex justify-between gap-4 border-t border-line pt-3">
              <span className="font-semibold text-brand-900">Order total</span>
              <strong className="text-lg text-brand-900">
                {formatKes(order.total_amount)}
              </strong>
            </div>
          </div>
        </section>

        {order.payment_method === "mpesa" && (
          <section className="rounded-card border border-line bg-white p-5 shadow-soft sm:p-7">
            <h2 className="font-display text-xl font-semibold text-brand-900">
              M-Pesa payment
            </h2>

            {isPaid ? (
              <div className="mt-4 rounded-xl border border-brand-200 bg-brand-50 p-4">
                <p className="font-semibold text-brand-900">
                  Payment verified
                </p>
                <p className="mt-1 text-sm leading-6 text-brand-800">
                  The shop’s payment system has verified your M-Pesa payment.
                </p>
              </div>
            ) : order.payment_timing === "on_delivery" ? (
              <div className="mt-4 rounded-xl border border-line bg-sand/50 p-4">
                <p className="font-semibold text-brand-900">
                  Payment is due at handover
                </p>
                <p className="mt-1 text-sm leading-6 text-ink-soft">
                  You do not need to make an online payment now. The shop will
                  arrange M-Pesa payment when your order is handed over.
                </p>
              </div>
            ) : (
              <>
                {isPending && (
                  <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-4">
                    <p className="font-semibold text-amber-900">
                      Payment verification pending
                    </p>
                    <p className="mt-1 text-sm leading-6 text-amber-800">
                      Do not request another payment prompt while this attempt
                      is pending. Check the existing payment status below.
                    </p>
                  </div>
                )}

                {canInitiatePayment && (
                  <div className="mt-4 space-y-4">
                    <p className="text-sm leading-6 text-ink-soft">
                      Request an M-Pesa prompt for{" "}
                      <strong className="text-brand-900">
                        {formatKes(order.total_amount)}
                      </strong>
                      . Check the phone number before continuing.
                    </p>

                    <label className="block">
                      <span className="text-sm font-semibold text-brand-900">
                        M-Pesa phone number
                      </span>
                      <input
                        type="tel"
                        autoComplete="tel"
                        maxLength={30}
                        value={phoneNumber}
                        onChange={(event) => setPhoneNumber(event.target.value)}
                        className="mt-2 min-h-12 w-full rounded-xl border border-line bg-white px-4 py-3 text-sm text-brand-900 outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-100"
                        placeholder="e.g. 07XX XXX XXX"
                      />
                    </label>

                    <button
                      type="button"
                      onClick={initiateMpesaPayment}
                      disabled={actionBusy}
                      className="flex min-h-12 w-full items-center justify-center rounded-pill bg-brand-800 px-5 py-3 text-sm font-bold text-white transition-colors hover:bg-brand-700 disabled:cursor-not-allowed disabled:opacity-60"
                    >
                      {actionBusy ? "Requesting payment…" : "Send M-Pesa prompt"}
                    </button>
                  </div>
                )}

                {canReconcilePayment && (
                  <button
                    type="button"
                    onClick={reconcileMpesaPayment}
                    disabled={actionBusy}
                    className="mt-5 flex min-h-12 w-full items-center justify-center rounded-pill bg-brand-800 px-5 py-3 text-sm font-bold text-white transition-colors hover:bg-brand-700 disabled:cursor-not-allowed disabled:opacity-60"
                  >
                    {actionBusy
                      ? "Checking payment…"
                      : "Check payment status"}
                  </button>
                )}

                {!isPending && !canInitiatePayment && (
                  <p className="mt-4 rounded-xl bg-sand/50 p-4 text-sm leading-6 text-ink-soft">
                    This order is not currently eligible for an upfront M-Pesa
                    prompt. Check the order status above or contact the shop
                    if you need assistance.
                  </p>
                )}
              </>
            )}

            {actionMessage && (
              <p
                role="status"
                className="mt-4 rounded-xl border border-brand-200 bg-brand-50 p-4 text-sm leading-6 text-brand-900"
              >
                {actionMessage}
              </p>
            )}

            {actionError && (
              <p
                role="alert"
                className="mt-4 rounded-xl border border-red-200 bg-red-50 p-4 text-sm leading-6 text-red-800"
              >
                {actionError}
              </p>
            )}

            <p className="mt-4 text-xs leading-5 text-ink-soft">
              An accepted payment request is not proof of payment. Your order
              will only show as paid after the payment has been verified.
            </p>
          </section>
        )}

        <div className="flex flex-col justify-center gap-3 sm:flex-row">
          <Link
            href="/products"
            className="inline-flex min-h-12 items-center justify-center rounded-pill bg-brand-800 px-6 py-3 text-sm font-bold text-white transition-colors hover:bg-brand-700"
          >
            Continue shopping
          </Link>
          <Link
            href="/"
            className="inline-flex min-h-12 items-center justify-center rounded-pill border border-line px-6 py-3 text-sm font-bold text-brand-800 transition-colors hover:bg-brand-50"
          >
            Back to home
          </Link>
        </div>
      </div>
    </main>
  );
}
