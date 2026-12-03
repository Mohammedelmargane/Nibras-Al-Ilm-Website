import { StoleTable } from "../../../../../../components/admin/configurator/StoleTable";

// §11's stole half of "configurator inventory CRUD" — the matrix of pairs the shop actually sells.
// The role guard, the admin bar and the sub-nav come from the section layout.
export default function AdminStolesPage() {
  return <StoleTable />;
}
