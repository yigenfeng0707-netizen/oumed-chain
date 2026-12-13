import { RoleGate } from "@/components/role-gate";

export default function FederationLayout({ children }: { children: React.ReactNode }) {
  return <RoleGate>{children}</RoleGate>;
}
