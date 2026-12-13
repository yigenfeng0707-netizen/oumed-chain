import { RoleGate } from "@/components/role-gate";

export default function GovernanceLayout({ children }: { children: React.ReactNode }) {
  return <RoleGate>{children}</RoleGate>;
}
