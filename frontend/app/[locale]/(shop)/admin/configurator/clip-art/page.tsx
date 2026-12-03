import { ClipArtTable } from "../../../../../../components/admin/configurator/ClipArtTable";

// §11's clip-art half of "configurator inventory CRUD" — the §5.7 library the customer searches,
// inserts from and recolours. The role guard, the admin bar and the sub-nav come from the section
// layout.
export default function AdminClipArtPage() {
  return <ClipArtTable />;
}
