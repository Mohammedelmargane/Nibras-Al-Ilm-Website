import { VinylColorTable } from "../../../../../../components/admin/configurator/VinylColorTable";

// §11's vinyl half of "configurator inventory CRUD" — the restocking screen. The role guard, the
// admin bar and the sub-nav come from the section layout, so this is only the screen itself.
export default function AdminVinylColorsPage() {
  return <VinylColorTable />;
}
