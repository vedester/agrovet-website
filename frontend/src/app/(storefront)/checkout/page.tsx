"use client";

import { useEffect, useState, type FormEvent } from "react";
import Image from "next/image";
import Link from "next/link";
import { useRouter } from "next/navigation";

import { useCart } from "@/features/cart/cart-context";
import { formatKes, parsePriceToCents } from "@/lib/money";

type OrderResponse = {
  detail: string;
  order: {
    reference: string;
    status: string;
    status_label: string;
    subtotal: string;
    delivery_fee_confirmed: boolean;
  };
};

type DeliveryLocation = {
  id: number;
  name: string;
  deliveryFeeCents: number;
  freeDeliveryThresholdCents: number | null;
};

type DeliveryZone = {
  id: number;
  name: string;
  locations: DeliveryLocation[];
};

const CHECKOUT_INTENT_STORAGE_KEY = "agrovet:checkout-intent:v1";

async function getCheckoutIdempotencyKey(requestBody: unknown): Promise<string> {
  const encoded = new TextEncoder().encode(JSON.stringify(requestBody));
  const digest = await crypto.subtle.digest("SHA-256", encoded);
  const fingerprint = Array.from(new Uint8Array(digest))
    .map((byte) => byte.toString(16).padStart(2, "0"))
    .join("");

  const existingRaw = sessionStorage.getItem(CHECKOUT_INTENT_STORAGE_KEY);

  if (existingRaw) {
    try {
      const existing: unknown = JSON.parse(existingRaw);

      if (
        existing &&
        typeof existing === "object" &&
        "key" in existing &&
        typeof existing.key === "string" &&
        "fingerprint" in existing &&
        typeof existing.fingerprint === "string"
      ) {
        if (existing.fingerprint !== fingerprint) {
          throw new Error(
            "A previous order submission may still be processing. Do not submit a different order yet. Please return to the original checkout details or contact the shop to confirm the previous submission.",
          );
        }

        return existing.key;
      }
    } catch (cause) {
      if (cause instanceof Error && cause.message.startsWith("A previous order")) {
        throw cause;
      }
    }

    sessionStorage.removeItem(CHECKOUT_INTENT_STORAGE_KEY);
  }

  const key = crypto.randomUUID();

  sessionStorage.setItem(
    CHECKOUT_INTENT_STORAGE_KEY,
    JSON.stringify({ key, fingerprint }),
  );

  return key;
}

function getErrorMessage(payload: unknown): string {
  if (!payload || typeof payload !== "object") {
    return "We could not submit your order. Please try again.";
  }

  const data = payload as {
    detail?: unknown;
    errors?: Record<string, unknown>;
  };

  if (typeof data.detail === "string") {
    return data.detail;
  }

  if (data.errors) {
    const firstError = Object.values(data.errors).flat()[0];

    if (typeof firstError === "string") {
      return firstError;
    }
  }

  return "Please check your details and try again.";
}

export default function CheckoutPage() {
  const router = useRouter();
  const { items, subtotalCents, hydrated, clearCart } = useCart();

  const [customerName, setCustomerName] = useState("");
  const [customerEmail, setCustomerEmail] = useState("");
  const [customerPhone, setCustomerPhone] = useState("");
  const [fulfilmentMethod, setFulfilmentMethod] = useState<
    "delivery" | "collection"
  >("delivery");
  const [deliveryZones, setDeliveryZones] = useState<DeliveryZone[]>([]);
  const [deliveryOptionsLoading, setDeliveryOptionsLoading] = useState(true);
  const [deliveryOptionsError, setDeliveryOptionsError] = useState("");
  const [selectedLocationId, setSelectedLocationId] = useState("");
  const [deliveryAddress, setDeliveryAddress] = useState("");
  const [deliveryInstructions, setDeliveryInstructions] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [paymentTiming, setPaymentTiming] = useState<"upfront" | "on_delivery">(
    "upfront",
  );

  useEffect(() => {
    const controller = new AbortController();

    void Promise.resolve().then(async () => {
      try {
        const response = await fetch("/api/shop/site/delivery", {
          headers: { Accept: "application/json" },
          cache: "no-store",
          signal: controller.signal,
        });

        const payload: unknown = await response.json().catch(() => null);

        if (!response.ok) {
          throw new Error("Delivery options could not be loaded.");
        }

        if (
          !payload ||
          typeof payload !== "object" ||
          !("zones" in payload) ||
          !Array.isArray(payload.zones)
        ) {
          throw new Error("The delivery options response was invalid.");
        }

        const zones: DeliveryZone[] = payload.zones.map((zone: unknown) => {
          if (
            !zone ||
            typeof zone !== "object" ||
            !("id" in zone) ||
            typeof zone.id !== "number" ||
            !("name" in zone) ||
            typeof zone.name !== "string" ||
            !("locations" in zone) ||
            !Array.isArray(zone.locations)
          ) {
            throw new Error("The delivery options response was invalid.");
          }

          return {
            id: zone.id,
            name: zone.name,
            locations: zone.locations.map((location: unknown) => {
              if (
                !location ||
                typeof location !== "object" ||
                !("id" in location) ||
                typeof location.id !== "number" ||
                !("name" in location) ||
                typeof location.name !== "string" ||
                !("delivery_fee" in location) ||
                typeof location.delivery_fee !== "string" ||
                !("free_delivery_threshold" in location) ||
                !(
                  location.free_delivery_threshold === null ||
                  typeof location.free_delivery_threshold === "string"
                )
              ) {
                throw new Error("The delivery options response was invalid.");
              }

              return {
                id: location.id,
                name: location.name,
                deliveryFeeCents: parsePriceToCents(location.delivery_fee),
                freeDeliveryThresholdCents:
                  location.free_delivery_threshold === null
                    ? null
                    : parsePriceToCents(location.free_delivery_threshold),
              };
            }),
          };
        });

        if (!controller.signal.aborted) {
          setDeliveryZones(zones);
          setDeliveryOptionsError("");
        }
      } catch (cause) {
        if (!controller.signal.aborted) {
          setDeliveryOptionsError(
            cause instanceof Error
              ? cause.message
              : "Delivery options could not be loaded. Please try again.",
          );
        }
      } finally {
        if (!controller.signal.aborted) {
          setDeliveryOptionsLoading(false);
        }
      }
    });

    return () => controller.abort();
  }, []);

  const selectedDeliveryLocation = deliveryZones
    .flatMap((zone) => zone.locations)
    .find((location) => String(location.id) === selectedLocationId);

  const deliveryFeeCents =
    fulfilmentMethod === "collection"
      ? 0
      : selectedDeliveryLocation &&
          selectedDeliveryLocation.freeDeliveryThresholdCents !== null &&
          subtotalCents >=
            selectedDeliveryLocation.freeDeliveryThresholdCents
        ? 0
        : (selectedDeliveryLocation?.deliveryFeeCents ?? 0);

  const estimatedTotalCents = subtotalCents + deliveryFeeCents;

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    if (submitting || items.length === 0) return;

    if (!customerEmail.trim()) {
      setError("Please enter your email address.");
      return;
    }

    if (fulfilmentMethod === "delivery") {
      if (!selectedDeliveryLocation) {
        setError("Please select an available delivery location.");
        return;
      }

      if (!deliveryAddress.trim()) {
        setError("Please enter your delivery address or landmark.");
        return;
      }
    }

    setError("");
    setSubmitting(true);

    try {
      const requestBody = {
        customer_name: customerName.trim(),
        customer_email: customerEmail.trim(),
        customer_phone: customerPhone.trim(),
        fulfilment_method: fulfilmentMethod,
        ...(fulfilmentMethod === "delivery"
          ? {
              delivery_location_id: Number(selectedLocationId),
              delivery_address: deliveryAddress.trim(),
              delivery_instructions: deliveryInstructions.trim(),
            }
          : {}),
        payment_method: "mpesa",
        payment_timing: paymentTiming,
        items: items.map((item) => ({
          product_id: item.productId,
          quantity: item.quantity,
        })),
      };

      const idempotencyKey = await getCheckoutIdempotencyKey(requestBody);

      const response = await fetch("/api/shop/orders", {
        method: "POST",
        headers: {
          Accept: "application/json",
          "Content-Type": "application/json",
          "Idempotency-Key": idempotencyKey,
        },
        body: JSON.stringify(requestBody),
      });

      const payload: unknown = await response.json().catch(() => null);

      if (!response.ok) {
        if (response.status === 400 || response.status === 422) {
          sessionStorage.removeItem(CHECKOUT_INTENT_STORAGE_KEY);
        }

        throw new Error(getErrorMessage(payload));
      }

      if (
        !payload ||
        typeof payload !== "object" ||
        !("order" in payload) ||
        typeof payload.order !== "object" ||
        payload.order === null ||
        !("reference" in payload.order) ||
        typeof payload.order.reference !== "string"
      ) {
        throw new Error(
          "The order response was incomplete. Please contact the shop before trying again.",
        );
      }

      const result = payload as OrderResponse;

      sessionStorage.removeItem(CHECKOUT_INTENT_STORAGE_KEY);
      clearCart();
      router.push(
        `/order-confirmation/${encodeURIComponent(result.order.reference)}`,
      );
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : "Something went wrong. Please try again.",
      );
      setSubmitting(false);
    }
  }

  if (!hydrated) {
    return (
      <div className="mx-auto max-w-5xl px-5 py-16 text-ink-soft">
        Loading checkout…
      </div>
    );
  }

  if (items.length === 0) {
    return (
      <div className="min-h-[60vh] bg-cream">
        <div className="mx-auto max-w-3xl px-5 py-16 text-center">
          <h1 className="font-display text-3xl font-semibold text-brand-900">
            Your cart is empty
          </h1>
          <p className="mt-3 text-sm leading-6 text-ink-soft">
            Add products to your cart before proceeding to checkout.
          </p>
          <Link
            href="/products"
            className="mt-6 inline-flex min-h-12 items-center rounded-pill bg-brand-800 px-6 py-3 text-sm font-bold text-white hover:bg-brand-700"
          >
            Browse products
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-[60vh] bg-cream">
      <div className="mx-auto max-w-6xl px-5 py-10 sm:px-6 sm:py-14">
        <p className="text-xs font-bold tracking-[0.16em] text-brand-700 uppercase">
          Secure order submission
        </p>

        <h1 className="mt-2 font-display text-3xl font-semibold text-brand-900 sm:text-4xl">
          Checkout
        </h1>

        <p className="mt-3 max-w-2xl text-sm leading-6 text-ink-soft">
          Provide your contact details and choose delivery or collection.
          Delivery charges are calculated from the location you select and
          shown before you submit your order.
        </p>

        <form
          onSubmit={handleSubmit}
          className="mt-8 grid items-start gap-8 lg:grid-cols-[1fr_360px]"
        >
          <div className="space-y-6">
            <section className="rounded-card border border-line bg-white p-5 shadow-soft sm:p-7">
              <h2 className="font-display text-xl font-semibold text-brand-900">
                Contact information
              </h2>

              <div className="mt-5 grid gap-5 sm:grid-cols-2">
                <label className="block sm:col-span-2">
                  <span className="text-sm font-semibold text-brand-900">
                    Full name *
                  </span>
                  <input
                    required
                    maxLength={200}
                    autoComplete="name"
                    value={customerName}
                    onChange={(event) => setCustomerName(event.target.value)}
                    className="mt-2 min-h-12 w-full rounded-xl border border-line bg-white px-4 py-3 text-sm text-brand-900 outline-none transition focus:border-brand-500 focus:ring-2 focus:ring-brand-100"
                    placeholder="Your full name"
                  />
                </label>

                <label className="block">
                  <span className="text-sm font-semibold text-brand-900">
                    Phone number *
                  </span>
                  <input
                    required
                    type="tel"
                    maxLength={30}
                    autoComplete="tel"
                    value={customerPhone}
                    onChange={(event) => setCustomerPhone(event.target.value)}
                    className="mt-2 min-h-12 w-full rounded-xl border border-line bg-white px-4 py-3 text-sm text-brand-900 outline-none transition focus:border-brand-500 focus:ring-2 focus:ring-brand-100"
                    placeholder="e.g. 07XX XXX XXX"
                  />
                </label>

                <label className="block">
                  <span className="text-sm font-semibold text-brand-900">
                    Email address *
                  </span>
                  <input
                    type="email"
                    maxLength={254}
                    autoComplete="email"
                    required
                    value={customerEmail}
                    onChange={(event) => setCustomerEmail(event.target.value)}
                    className="mt-2 min-h-12 w-full rounded-xl border border-line bg-white px-4 py-3 text-sm text-brand-900 outline-none transition focus:border-brand-500 focus:ring-2 focus:ring-brand-100"
                    placeholder="you@example.com"
                  />
                </label>
              </div>
            </section>

            <section className="rounded-card border border-line bg-white p-5 shadow-soft sm:p-7">
              <h2 className="font-display text-xl font-semibold text-brand-900">
                Fulfilment method
              </h2>

              <div className="mt-5 grid gap-3 sm:grid-cols-2">
                <label className="flex cursor-pointer items-start gap-3 rounded-xl border border-line p-4">
                  <input
                    type="radio"
                    name="fulfilment_method"
                    value="delivery"
                    checked={fulfilmentMethod === "delivery"}
                    onChange={() => setFulfilmentMethod("delivery")}
                    className="mt-1 accent-brand-800"
                  />
                  <span>
                    <span className="block text-sm font-semibold text-brand-900">
                      Delivery
                    </span>
                    <span className="mt-1 block text-xs leading-5 text-ink-soft">
                      Have your order delivered to your location.
                    </span>
                  </span>
                </label>

                <label className="flex cursor-pointer items-start gap-3 rounded-xl border border-line p-4">
                  <input
                    type="radio"
                    name="fulfilment_method"
                    value="collection"
                    checked={fulfilmentMethod === "collection"}
                    onChange={() => setFulfilmentMethod("collection")}
                    className="mt-1 accent-brand-800"
                  />
                  <span>
                    <span className="block text-sm font-semibold text-brand-900">
                      Collection
                    </span>
                    <span className="mt-1 block text-xs leading-5 text-ink-soft">
                      Collect your order from the shop. No delivery fee.
                    </span>
                  </span>
                </label>
              </div>

              {fulfilmentMethod === "delivery" ? (
                <div className="mt-5 space-y-5">
                  {deliveryOptionsLoading ? (
                    <p className="text-sm text-ink-soft">
                      Loading available delivery locations…
                    </p>
                  ) : deliveryOptionsError ? (
                    <div
                      role="alert"
                      className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm leading-6 text-red-800"
                    >
                      {deliveryOptionsError}
                    </div>
                  ) : deliveryZones.every(
                      (zone) => zone.locations.length === 0,
                    ) ? (
                    <p className="rounded-xl bg-sand/70 p-4 text-sm leading-6 text-ink-soft">
                      No delivery locations are currently available. Please
                      choose collection or contact the shop.
                    </p>
                  ) : (
                    <label className="block">
                      <span className="text-sm font-semibold text-brand-900">
                        Delivery location *
                      </span>
                      <select
                        required
                        value={selectedLocationId}
                        onChange={(event) =>
                          setSelectedLocationId(event.target.value)
                        }
                        className="mt-2 min-h-12 w-full rounded-xl border border-line bg-white px-4 py-3 text-sm text-brand-900 outline-none transition focus:border-brand-500 focus:ring-2 focus:ring-brand-100"
                      >
                        <option value="">Choose your delivery location</option>
                        {deliveryZones.map((zone) => (
                          <optgroup key={zone.id} label={zone.name}>
                            {zone.locations.map((location) => (
                              <option
                                key={location.id}
                                value={String(location.id)}
                              >
                                {location.name}
                              </option>
                            ))}
                          </optgroup>
                        ))}
                      </select>
                    </label>
                  )}

                  <label className="block">
                    <span className="text-sm font-semibold text-brand-900">
                      Detailed delivery address or landmark *
                    </span>
                    <textarea
                      required
                      maxLength={2000}
                      rows={3}
                      autoComplete="street-address"
                      value={deliveryAddress}
                      onChange={(event) =>
                        setDeliveryAddress(event.target.value)
                      }
                      className="mt-2 w-full rounded-xl border border-line bg-white px-4 py-3 text-sm text-brand-900 outline-none transition focus:border-brand-500 focus:ring-2 focus:ring-brand-100"
                      placeholder="Estate, road, building, house number or nearby landmark"
                    />
                    <span className="mt-2 block text-xs leading-5 text-ink-soft">
                      The selected location determines the delivery charge.
                      Use this field for the specific address and directions.
                    </span>
                  </label>

                  <label className="block">
                    <span className="text-sm font-semibold text-brand-900">
                      Additional delivery instructions
                    </span>
                    <textarea
                      maxLength={2000}
                      rows={3}
                      value={deliveryInstructions}
                      onChange={(event) =>
                        setDeliveryInstructions(event.target.value)
                      }
                      className="mt-2 w-full rounded-xl border border-line bg-white px-4 py-3 text-sm text-brand-900 outline-none transition focus:border-brand-500 focus:ring-2 focus:ring-brand-100"
                      placeholder="Optional directions or preferred delivery arrangements"
                    />
                  </label>
                </div>
              ) : (
                <p className="mt-5 rounded-xl bg-brand-50 p-4 text-sm leading-6 text-brand-900">
                  You have selected collection. No delivery address or delivery
                  charge is required. The shop will confirm collection
                  arrangements after reviewing your order.
                </p>
              )}
            </section>

            <section className="rounded-card border border-line bg-white p-5 shadow-soft sm:p-7">
              <h2 className="font-display text-xl font-semibold text-brand-900">
                M-Pesa payment
              </h2>

              <p className="mt-2 text-sm leading-6 text-ink-soft">
                Choose when you want to pay. Your order total includes the
                delivery fee, where applicable.
              </p>

              <div className="mt-5 space-y-3">
                <label className="flex cursor-pointer items-start gap-3 rounded-xl border border-line p-4">
                  <input
                    type="radio"
                    name="payment_timing"
                    value="upfront"
                    checked={paymentTiming === "upfront"}
                    onChange={() => setPaymentTiming("upfront")}
                    className="mt-1 accent-brand-800"
                  />
                  <span>
                    <span className="block text-sm font-semibold text-brand-900">
                      Pay now
                    </span>
                    <span className="mt-1 block text-xs leading-5 text-ink-soft">
                      After submitting your order, you can request an M-Pesa
                      STK prompt on your phone.
                    </span>
                  </span>
                </label>

                <label className="flex cursor-pointer items-start gap-3 rounded-xl border border-line p-4">
                  <input
                    type="radio"
                    name="payment_timing"
                    value="on_delivery"
                    checked={paymentTiming === "on_delivery"}
                    onChange={() => setPaymentTiming("on_delivery")}
                    className="mt-1 accent-brand-800"
                  />
                  <span>
                    <span className="block text-sm font-semibold text-brand-900">
                      Pay on delivery
                    </span>
                    <span className="mt-1 block text-xs leading-5 text-ink-soft">
                      No payment is collected now. The shop will arrange
                      M-Pesa payment when your order is handed over.
                    </span>
                  </span>
                </label>
              </div>

              <p className="mt-4 text-xs leading-5 text-ink-soft">
                Submitting an order does not mean payment has been made or
                confirmed. You will be able to view its payment status on the
                order confirmation page.
              </p>
            </section>
          </div>

          <aside className="rounded-card border border-line bg-white p-5 shadow-soft sm:p-6 lg:sticky lg:top-6">
            <h2 className="font-display text-xl font-semibold text-brand-900">
              Order summary
            </h2>

            <div className="mt-5 space-y-4">
              {items.map((item) => (
                <div
                  key={item.productId}
                  className="flex items-center gap-3"
                >
                  <div className="relative size-14 shrink-0 overflow-hidden rounded-lg bg-brand-50">
                    {item.image ? (
                      <Image
                        src={item.image}
                        alt=""
                        fill
                        sizes="56px"
                        className="object-cover"
                      />
                    ) : (
                      <span className="flex h-full items-center justify-center text-xl text-brand-300">
                        ✳
                      </span>
                    )}
                  </div>

                  <div className="min-w-0 flex-1">
                    <p className="line-clamp-2 text-sm font-semibold text-brand-900">
                      {item.name}
                    </p>
                    <p className="mt-1 text-xs text-ink-soft">
                      Qty {item.quantity}
                    </p>
                  </div>

                  <p className="shrink-0 text-sm font-semibold text-brand-900">
                    {formatKes(item.unitPriceCents * item.quantity)}
                  </p>
                </div>
              ))}
            </div>

            <div className="mt-5 space-y-3 border-t border-line pt-5 text-sm">
              <div className="flex justify-between gap-3">
                <span className="text-ink-soft">Product subtotal</span>
                <strong className="text-brand-900">
                  {formatKes(subtotalCents)}
                </strong>
              </div>

              <div className="flex justify-between gap-3">
                <span className="text-ink-soft">
                  {fulfilmentMethod === "collection"
                    ? "Collection"
                    : "Delivery fee"}
                </span>
                <strong className="text-brand-900">
                  {fulfilmentMethod === "collection"
                    ? "Free"
                    : selectedDeliveryLocation
                      ? formatKes(deliveryFeeCents)
                      : "Select a location"}
                </strong>
              </div>

              <div className="flex justify-between gap-3 border-t border-line pt-3">
                <span className="font-semibold text-brand-900">
                  Estimated total
                </span>
                <strong className="text-brand-900">
                  {formatKes(estimatedTotalCents)}
                </strong>
              </div>
            </div>

            <p className="mt-4 rounded-xl bg-sand/70 p-3 text-xs leading-5 text-ink-soft">
              {selectedDeliveryLocation &&
              fulfilmentMethod === "delivery" &&
              deliveryFeeCents === 0
                ? "Free delivery applies to this location at your current product subtotal."
                : "The delivery fee is calculated from the selected location. The backend will verify current product prices and calculate the authoritative order total when you submit."}
              {" "}Stock is reserved when your order is submitted. The shop will
              review the order and confirm fulfilment arrangements.
            </p>

            {error && (
              <div
                role="alert"
                className="mt-5 rounded-xl border border-red-200 bg-red-50 p-3 text-sm leading-6 text-red-800"
              >
                {error}
              </div>
            )}

            <button
              type="submit"
              disabled={
                submitting ||
                (fulfilmentMethod === "delivery" &&
                  (deliveryOptionsLoading ||
                    !selectedDeliveryLocation ||
                    Boolean(deliveryOptionsError)))
              }
              className="mt-6 flex min-h-13 w-full items-center justify-center rounded-pill bg-brand-800 px-5 py-3 text-sm font-bold text-white transition-colors hover:bg-brand-700 focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-accent-500 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {submitting ? "Submitting order…" : "Place order"}
            </button>

            <Link
              href="/cart"
              className="mt-4 block text-center text-sm font-semibold text-brand-800 hover:underline"
            >
              Return to cart
            </Link>
          </aside>
        </form>
      </div>
    </div>
  );
}
