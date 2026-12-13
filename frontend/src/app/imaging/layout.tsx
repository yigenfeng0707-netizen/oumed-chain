import { RoleGate } from "@/components/role-gate";

export default function ImagingLayout({ children }: { children: React.ReactNode }) {
  return <RoleGate>{children}</RoleGate>;
}
