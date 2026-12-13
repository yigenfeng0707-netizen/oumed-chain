import { RoleGate } from "@/components/role-gate";

export default function DataSpaceLayout({ children }: { children: React.ReactNode }) {
  return <RoleGate>{children}</RoleGate>;
}
