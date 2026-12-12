import MyOrdersClient from "./MyOrdersClient";

export const metadata = {
  title: "My Orders | Agrovet",
  description: "Access and track your Agrovet orders.",
};

export default function MyOrdersPage() {
  return <MyOrdersClient />;
}
