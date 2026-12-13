import { RoleGate } from "@/components/role-gate";

export default function MarketplaceLayout({ children }: { children: React.ReactNode }) {
  return <RoleGate>{children}</RoleGate>;
}
