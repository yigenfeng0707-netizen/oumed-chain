import { RoleGate } from "@/components/role-gate";

export default function OntologyLayout({ children }: { children: React.ReactNode }) {
  return <RoleGate>{children}</RoleGate>;
}
