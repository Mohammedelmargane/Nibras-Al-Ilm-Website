import { TemplateTable } from "../../../../../../components/admin/configurator/TemplateTable";

// §11's template half of "configurator inventory CRUD" — the §5.7 pre-built designs a customer can
// load and edit. The role guard, the admin bar and the sub-nav come from the section layout.
export default function AdminTemplatesPage() {
  return <TemplateTable />;
}
