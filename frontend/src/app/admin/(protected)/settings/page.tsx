import DeliverySettings from "@/features/admin/settings/components/DeliverySettings";
import SiteSettingsForm from "@/features/admin/settings/components/SiteSettingsForm";

export const instant = false;

export default function AdminSettingsPage() {
  return (
    <div className="space-y-8">
      <SiteSettingsForm />
      <DeliverySettings />
    </div>
  );
}
