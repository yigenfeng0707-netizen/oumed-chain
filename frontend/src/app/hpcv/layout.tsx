import { RoleGate } from "@/components/role-gate";

export default function HpcvLayout({ children }: { children: React.ReactNode }) {
  return <RoleGate>{children}</RoleGate>;
}
