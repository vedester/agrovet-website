"use client";

import { useCallback, useEffect, useState } from "react";

type OrderSummary = {
  reference: string;
  status: string;
  status_label: string;
  payment_method: string;
  payment_method_label: string;
  payment_status: string;
  subtotal: string;
  delivery_fee: string;
  delivery_fee_confirmed: boolean;
  total_amount: string;
  item_count: number;
  created_at: string;
  fulfilment_method: string;
  delivery_zone_name: string;
  delivery_location_name: string;
};

type OrderItem = {
  id: number;
  product_name: string;
  sku: string;
  pack_size: string;
  quantity: number;
  unit_price: string;
  line_total: string;
};

type DeliveryEvent = {
  event_type: string;
  event_type_label: string;
  message: string;
  estimated_delivery_start: string | null;
  estimated_delivery_end: string | null;
  created_at: string;
};

type OrderDetail = OrderSummary & {
  customer_name: string;
  customer_email: string;
  customer_phone: string;
  delivery_address: string;
  delivery_instructions: string;
  payment_timing: string;
  payment_status_label: string;
  delivery_speed: string;
  delivery_speed_label: string;
  estimated_delivery_start: string | null;
  estimated_delivery_end: string | null;
  updated_at: string;
  items: OrderItem[];
  delivery_events: DeliveryEvent[];
};

type ApiError = {
  detail?: string;
  error?: string;
  message?: string;
};

function formatKes(value: string | number | undefined) {
  const amount = Number(value ?? 0);

  return new Intl.NumberFormat("en-KE", {
    style: "currency",
    currency: "KES",
    maximumFractionDigits: 2,
  }).format(Number.isFinite(amount) ? amount : 0);
}

function formatDate(value: string | null | undefined) {
  if (!value) return "Not yet provided";

  const date = new Date(value);

  if (Number.isNaN(date.getTime())) return "Not yet provided";

  return new Intl.DateTimeFormat("en-KE", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date);
}

async function readError(response: Response) {
  try {
    const body = (await response.json()) as ApiError;
    return body.detail || body.error || body.message || "Something went wrong. Please try again.";
  } catch {
    return "Something went wrong. Please try again.";
  }
}

function extractOrders(payload: unknown): OrderSummary[] {
  if (Array.isArray(payload)) return payload as OrderSummary[];

  if (
    payload &&
    typeof payload === "object" &&
    "results" in payload &&
    Array.isArray(payload.results)
  ) {
    return payload.results as OrderSummary[];
  }

  return [];
}

function StatusPill({ children }: { children: string }) {
  return (
    <span className="inline-flex rounded-full bg-emerald-50 px-3 py-1 text-xs font-semibold text-emerald-800 ring-1 ring-inset ring-emerald-700/10">
      {children}
    </span>
  );
}

export default function MyOrdersClient() {
  const [phone, setPhone] = useState("");
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [stage, setStage] = useState<"phone" | "code" | "orders">("phone");
  const [orders, setOrders] = useState<OrderSummary[]>([]);
  const [selectedOrder, setSelectedOrder] = useState<OrderDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const loadOrders = useCallback(async () => {
    const response = await fetch("/api/shop/customer/orders", {
      method: "GET",
      cache: "no-store",
    });

    if (response.status === 401) {
      setStage("phone");
      setOrders([]);
      setSelectedOrder(null);
      return false;
    }

    if (!response.ok) {
      throw new Error(await readError(response));
    }

    const payload: unknown = await response.json();
    setOrders(extractOrders(payload));
    setStage("orders");
    return true;
  }, []);

  useEffect(() => {
    let active = true;

    async function checkExistingSession() {
      try {
        const response = await fetch("/api/shop/customer/orders", {
          method: "GET",
          cache: "no-store",
        });

        if (!active) return;

        if (response.status === 401) {
          setStage("phone");
          return;
        }

        if (!response.ok) {
          throw new Error(await readError(response));
        }

        const payload: unknown = await response.json();

        if (!active) return;

        setOrders(extractOrders(payload));
        setStage("orders");
      } catch (caught) {
        if (active) {
          setError(
            caught instanceof Error
              ? caught.message
              : "Unable to load your orders.",
          );
        }
      } finally {
        if (active) setLoading(false);
      }
    }

    void checkExistingSession();

    return () => {
      active = false;
    };
  }, []);

  async function requestCode(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setNotice("");
    setSubmitting(true);

    try {
      const response = await fetch(
        "/api/shop/customer/phone/request-otp",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            phone_number: phone.trim(),
            email: email.trim(),
          }),
        },
      );

      if (!response.ok) {
        throw new Error(await readError(response));
      }

      setStage("code");
      setNotice(
        "If an order matches the supplied phone number and email address, a verification code will be sent.",
      );
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : "Unable to request a verification code.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  async function verifyCode(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setNotice("");
    setSubmitting(true);

    try {
      const response = await fetch(
        "/api/shop/customer/phone/verify-otp",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            phone_number: phone.trim(),
            email: email.trim(),
            code: code.trim(),
          }),
        },
      );

      if (!response.ok) {
        throw new Error(await readError(response));
      }

      const authenticated = await loadOrders();

      if (!authenticated) {
        throw new Error("Your session could not be established. Please try again.");
      }

      setCode("");
      setNotice("");
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : "Unable to verify the code.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  async function openOrder(reference: string) {
    setError("");
    setSelectedOrder(null);
    setSubmitting(true);

    try {
      const response = await fetch(
        `/api/shop/customer/orders/${encodeURIComponent(reference)}`,
        { method: "GET", cache: "no-store" },
      );

      if (response.status === 401) {
        setStage("phone");
        setOrders([]);
        throw new Error("Your session has expired. Please verify your phone number again.");
      }

      if (!response.ok) {
        throw new Error(await readError(response));
      }

      setSelectedOrder((await response.json()) as OrderDetail);
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : "Unable to load this order.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  async function logout() {
    setError("");
    setSubmitting(true);

    try {
      const response = await fetch(
        "/api/shop/customer/phone/logout",
        { method: "POST" },
      );

      if (!response.ok) {
        throw new Error(await readError(response));
      }

      setOrders([]);
      setSelectedOrder(null);
      setPhone("");
      setEmail("");
      setCode("");
      setStage("phone");
      setNotice("You have been signed out.");
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : "Unable to sign out. Please try again.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  if (loading) {
    return (
      <main className="mx-auto min-h-[55vh] max-w-6xl px-4 py-16 sm:px-6 lg:px-8">
        <p className="text-sm text-stone-600">Loading your orders...</p>
      </main>
    );
  }

  return (
    <main className="mx-auto min-h-[65vh] max-w-6xl px-4 py-10 sm:px-6 sm:py-14 lg:px-8">
      <div className="mb-9 max-w-2xl">
        <p className="text-sm font-semibold uppercase tracking-[0.18em] text-emerald-800">
          Customer account
        </p>
        <h1 className="mt-2 text-3xl font-semibold tracking-tight text-stone-950 sm:text-4xl">
          My Orders
        </h1>
        <p className="mt-3 text-sm leading-6 text-stone-600 sm:text-base">
          View your purchases and follow the progress of your orders.
        </p>
      </div>

      {error && (
        <div
          role="alert"
          className="mb-6 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800"
        >
          {error}
        </div>
      )}

      {notice && (
        <div
          role="status"
          className="mb-6 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900"
        >
          {notice}
        </div>
      )}

      {stage === "phone" && (
        <section className="max-w-xl rounded-2xl border border-stone-200 bg-white p-6 shadow-sm sm:p-8">
          <h2 className="text-xl font-semibold text-stone-950">
            Access your orders
          </h2>
          <p className="mt-2 text-sm leading-6 text-stone-600">
            Enter the phone number and email address you used when placing
            your order. We will send a code only if both details match an order.
          </p>

          <form onSubmit={requestCode} className="mt-6 space-y-4">
            <div>
              <label
                htmlFor="customer-phone"
                className="mb-2 block text-sm font-medium text-stone-800"
              >
                Phone number
              </label>
              <input
                id="customer-phone"
                type="tel"
                autoComplete="tel"
                required
                value={phone}
                onChange={(event) => setPhone(event.target.value)}
                placeholder="e.g. 07XXXXXXXX"
                className="w-full rounded-xl border border-stone-300 bg-white px-4 py-3 text-sm text-stone-950 outline-none transition focus:border-emerald-700 focus:ring-2 focus:ring-emerald-700/15"
              />
            </div>

            <div>
              <label
                htmlFor="customer-email"
                className="mb-2 block text-sm font-medium text-stone-800"
              >
                Email address
              </label>
              <input
                id="customer-email"
                type="email"
                autoComplete="email"
                maxLength={254}
                required
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                placeholder="you@example.com"
                className="w-full rounded-xl border border-stone-300 bg-white px-4 py-3 text-sm text-stone-950 outline-none transition focus:border-emerald-700 focus:ring-2 focus:ring-emerald-700/15"
              />
            </div>

            <button
              type="submit"
              disabled={submitting || !phone.trim() || !email.trim()}
              className="w-full rounded-xl bg-emerald-800 px-5 py-3 text-sm font-semibold text-white transition hover:bg-emerald-900 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {submitting ? "Requesting code..." : "Continue"}
            </button>
          </form>
        </section>
      )}

      {stage === "code" && (
        <section className="max-w-xl rounded-2xl border border-stone-200 bg-white p-6 shadow-sm sm:p-8">
          <h2 className="text-xl font-semibold text-stone-950">
            Verify your details
          </h2>
          <p className="mt-2 text-sm leading-6 text-stone-600">
            Enter the six-digit verification code sent to the email address
            you provided.
          </p>

          <form onSubmit={verifyCode} className="mt-6 space-y-4">
            <div>
              <label
                htmlFor="customer-otp"
                className="mb-2 block text-sm font-medium text-stone-800"
              >
                Verification code
              </label>
              <input
                id="customer-otp"
                type="text"
                inputMode="numeric"
                autoComplete="one-time-code"
                pattern="[0-9]{6}"
                maxLength={6}
                required
                value={code}
                onChange={(event) =>
                  setCode(event.target.value.replace(/\D/g, "").slice(0, 6))
                }
                placeholder="000000"
                className="w-full rounded-xl border border-stone-300 bg-white px-4 py-3 text-center text-xl tracking-[0.4em] text-stone-950 outline-none transition focus:border-emerald-700 focus:ring-2 focus:ring-emerald-700/15"
              />
            </div>

            <button
              type="submit"
              disabled={submitting || code.length !== 6}
              className="w-full rounded-xl bg-emerald-800 px-5 py-3 text-sm font-semibold text-white transition hover:bg-emerald-900 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {submitting ? "Verifying..." : "Verify and view orders"}
            </button>

            <button
              type="button"
              disabled={submitting}
              onClick={() => {
                setCode("");
                setError("");
                setNotice("");
                setStage("phone");
              }}
              className="w-full rounded-xl border border-stone-300 px-5 py-3 text-sm font-semibold text-stone-700 transition hover:bg-stone-50 disabled:opacity-60"
            >
              Change phone/email details
            </button>
          </form>
        </section>
      )}

      {stage === "orders" && (
        <section>
          <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-xl font-semibold text-stone-950">
                Your order history
              </h2>
              <p className="mt-1 text-sm text-stone-600">
                {orders.length} {orders.length === 1 ? "order" : "orders"} shown
              </p>
            </div>

            <button
              type="button"
              onClick={logout}
              disabled={submitting}
              className="rounded-xl border border-stone-300 px-4 py-2.5 text-sm font-semibold text-stone-700 transition hover:bg-stone-50 disabled:opacity-60"
            >
              Sign out
            </button>
          </div>

          {selectedOrder ? (
            <div className="rounded-2xl border border-stone-200 bg-white p-5 shadow-sm sm:p-7">
              <button
                type="button"
                onClick={() => setSelectedOrder(null)}
                className="mb-6 text-sm font-semibold text-emerald-800 hover:text-emerald-950"
              >
                ← Back to all orders
              </button>

              <div className="flex flex-wrap items-start justify-between gap-4 border-b border-stone-200 pb-5">
                <div>
                  <p className="text-xs font-medium uppercase tracking-wider text-stone-500">
                    Order reference
                  </p>
                  <h3 className="mt-1 text-xl font-semibold text-stone-950">
                    {selectedOrder.reference}
                  </h3>
                  <p className="mt-1 text-sm text-stone-500">
                    Placed {formatDate(selectedOrder.created_at)}
                  </p>
                </div>
                <StatusPill>{selectedOrder.status_label}</StatusPill>
              </div>

              <div className="grid gap-5 border-b border-stone-200 py-6 sm:grid-cols-2">
                <div>
                  <h4 className="text-sm font-semibold text-stone-900">
                    Payment
                  </h4>
                  <p className="mt-2 text-sm text-stone-600">
                    {selectedOrder.payment_method_label}
                  </p>
                  <p className="mt-1 text-sm text-stone-600">
                    {selectedOrder.payment_status_label}
                  </p>
                </div>
                <div>
                  <h4 className="text-sm font-semibold text-stone-900">
                    Fulfilment
                  </h4>
                  <p className="mt-2 text-sm text-stone-600">
                    {selectedOrder.fulfilment_method === "collection"
                      ? "Collection"
                      : "Delivery"}
                  </p>
                  {selectedOrder.delivery_location_name && (
                    <p className="mt-1 text-sm text-stone-600">
                      {selectedOrder.delivery_location_name}
                      {selectedOrder.delivery_zone_name
                        ? `, ${selectedOrder.delivery_zone_name}`
                        : ""}
                    </p>
                  )}
                  {selectedOrder.delivery_address && (
                    <p className="mt-1 text-sm text-stone-600">
                      {selectedOrder.delivery_address}
                    </p>
                  )}
                </div>
              </div>

              <div className="py-6">
                <h4 className="text-sm font-semibold text-stone-900">
                  Items ordered
                </h4>
                <div className="mt-3 divide-y divide-stone-100">
                  {selectedOrder.items.map((item) => (
                    <div
                      key={item.id}
                      className="flex flex-wrap justify-between gap-3 py-3 text-sm"
                    >
                      <div>
                        <p className="font-medium text-stone-900">
                          {item.product_name}
                        </p>
                        <p className="mt-1 text-stone-500">
                          {item.pack_size || item.sku} · Qty {item.quantity}
                        </p>
                      </div>
                      <p className="font-semibold text-stone-900">
                        {formatKes(item.line_total)}
                      </p>
                    </div>
                  ))}
                </div>

                <div className="mt-4 space-y-2 border-t border-stone-200 pt-4 text-sm">
                  <div className="flex justify-between text-stone-600">
                    <span>Subtotal</span>
                    <span>{formatKes(selectedOrder.subtotal)}</span>
                  </div>
                  <div className="flex justify-between text-stone-600">
                    <span>Delivery fee</span>
                    <span>{formatKes(selectedOrder.delivery_fee)}</span>
                  </div>
                  <div className="flex justify-between pt-2 text-base font-semibold text-stone-950">
                    <span>Total</span>
                    <span>{formatKes(selectedOrder.total_amount)}</span>
                  </div>
                </div>
              </div>

              {selectedOrder.delivery_events.length > 0 && (
                <div className="border-t border-stone-200 pt-6">
                  <h4 className="text-sm font-semibold text-stone-900">
                    Delivery updates
                  </h4>
                  <ol className="mt-4 space-y-5">
                    {selectedOrder.delivery_events.map((event, index) => (
                      <li key={`${event.created_at}-${index}`} className="flex gap-3">
                        <span className="mt-1.5 h-2.5 w-2.5 shrink-0 rounded-full bg-emerald-700" />
                        <div>
                          <p className="text-sm font-semibold text-stone-900">
                            {event.event_type_label}
                          </p>
                          {event.message && (
                            <p className="mt-1 text-sm text-stone-600">
                              {event.message}
                            </p>
                          )}
                          <p className="mt-1 text-xs text-stone-500">
                            {formatDate(event.created_at)}
                          </p>
                          {(event.estimated_delivery_start ||
                            event.estimated_delivery_end) && (
                            <p className="mt-1 text-xs text-stone-600">
                              Estimated delivery:{" "}
                              {formatDate(event.estimated_delivery_start)}
                              {" – "}
                              {formatDate(event.estimated_delivery_end)}
                            </p>
                          )}
                        </div>
                      </li>
                    ))}
                  </ol>
                </div>
              )}

              {selectedOrder.delivery_events.length === 0 && (
                <div className="border-t border-stone-200 pt-6">
                  <h4 className="text-sm font-semibold text-stone-900">
                    Delivery updates
                  </h4>
                  <p className="mt-2 text-sm text-stone-600">
                    No delivery updates have been added yet. Check back later.
                  </p>
                </div>
              )}
            </div>
          ) : orders.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-stone-300 bg-white px-6 py-12 text-center">
              <h3 className="text-lg font-semibold text-stone-950">
                No orders found
              </h3>
              <p className="mx-auto mt-2 max-w-md text-sm leading-6 text-stone-600">
                We could not find orders for this phone number. If you recently
                placed an order, check that you used the same phone number at
                checkout.
              </p>
              <button
                type="button"
                onClick={loadOrders}
                className="mt-5 rounded-xl bg-emerald-800 px-5 py-3 text-sm font-semibold text-white hover:bg-emerald-900"
              >
                Refresh orders
              </button>
            </div>
          ) : (
            <div className="grid gap-4">
              {orders.map((order) => (
                <article
                  key={order.reference}
                  className="rounded-2xl border border-stone-200 bg-white p-5 shadow-sm transition hover:border-emerald-800/30 sm:p-6"
                >
                  <div className="flex flex-wrap items-start justify-between gap-4">
                    <div>
                      <p className="text-xs font-medium uppercase tracking-wider text-stone-500">
                        Order reference
                      </p>
                      <h3 className="mt-1 font-semibold text-stone-950">
                        {order.reference}
                      </h3>
                      <p className="mt-1 text-sm text-stone-500">
                        {formatDate(order.created_at)}
                      </p>
                    </div>
                    <StatusPill>{order.status_label}</StatusPill>
                  </div>

                  <div className="mt-5 grid gap-3 border-t border-stone-100 pt-4 sm:grid-cols-3">
                    <div>
                      <p className="text-xs text-stone-500">Total</p>
                      <p className="mt-1 text-sm font-semibold text-stone-950">
                        {formatKes(order.total_amount)}
                      </p>
                    </div>
                    <div>
                      <p className="text-xs text-stone-500">Payment</p>
                      <p className="mt-1 text-sm font-medium text-stone-800">
                        {order.payment_status}
                      </p>
                    </div>
                    <div>
                      <p className="text-xs text-stone-500">Items</p>
                      <p className="mt-1 text-sm font-medium text-stone-800">
                        {order.item_count}
                      </p>
                    </div>
                  </div>

                  <button
                    type="button"
                    onClick={() => openOrder(order.reference)}
                    disabled={submitting}
                    className="mt-5 text-sm font-semibold text-emerald-800 hover:text-emerald-950 disabled:opacity-60"
                  >
                    View order details →
                  </button>
                </article>
              ))}
            </div>
          )}
        </section>
      )}
    </main>
  );
}
