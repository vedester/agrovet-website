import { Suspense } from "react";
import { notFound } from "next/navigation";

import OrderConfirmationClient from "./OrderConfirmationClient";

type OrderConfirmationPageProps = {
  params: Promise<{
    reference: string;
  }>;
};

async function OrderConfirmationContent({
  params,
}: OrderConfirmationPageProps) {
  const { reference } = await params;

  if (!/^AGV-[A-F0-9]{12}$/i.test(reference)) {
    notFound();
  }

  return <OrderConfirmationClient reference={reference.toUpperCase()} />;
}

export default function OrderConfirmationPage({
  params,
}: OrderConfirmationPageProps) {
  return (
    <Suspense
      fallback={
        <main className="min-h-[65vh] bg-cream px-5 py-16">
          <div className="mx-auto max-w-3xl rounded-card border border-line bg-white p-10 text-center">
            <p className="text-sm text-ink-soft">
              Loading your order details…
            </p>
          </div>
        </main>
      }
    >
      <OrderConfirmationContent params={params} />
    </Suspense>
  );
}
