/** Demo data for `npm run dev:mock`. All names and content are fictional. */
import { MockApi } from "./MockApi";

export const DEMO_PASSWORD = "athena-demo-password";
export const DEMO_ADMIN_EMAIL = "admin@athena.test";

export async function seedDemo(api: MockApi): Promise<void> {
  const admin = api.insertUser({
    email: DEMO_ADMIN_EMAIL,
    name: "Avery Admin",
    password: DEMO_PASSWORD,
    bio: "Clinical operations lead.",
  });
  const creator = api.insertUser({
    email: "casey@athena.test",
    name: "Casey Creator",
    password: DEMO_PASSWORD,
    role: "creator",
  });
  api.insertUser({ email: "riley@athena.test", name: "Riley Reader", password: DEMO_PASSWORD });

  api.signInAs(admin.id);
  const review = await api.createCategory({
    name: "Review",
    description: "Clinical review steps",
    exclusive: true,
    restricted: false,
    applies_to_cases: true,
    applies_to_users: false,
    applies_to_projects: false,
  });
  const steps = ["Triage", "Clinical review", "Approved"];
  const stepTags = [];
  for (const [position, name] of steps.entries()) {
    stepTags.push(await api.createTag({ name, color: ["#7FD3F5", "#10A5E7", "#1F9D6B"][position]!, category: review.id, position }));
  }
  const urgent = await api.createTag({ name: "Urgent", color: "#C2412D" });
  const followUp = await api.createTag({ name: "Follow-up", color: "#8A63D2" });

  await api.createAttribute({ entity_type: "case", key: "priority", label: "Priority", data_type: "choice", choices: ["Low", "Medium", "High"], is_required: false });
  await api.createAttribute({ entity_type: "case", key: "due_date", label: "Due date", data_type: "date", choices: [], is_required: false });

  const cardio = await api.createProject({ name: "Cardiology", description: "Cardiac pharmacogenomic reviews.", workflow: review.id, tags: [], attributes: {} });
  const onc = await api.createProject({ name: "Oncology", description: "Tumour panel interpretations.", workflow: review.id, tags: [], attributes: {} });
  await api.addMember(cardio.id, admin.id);
  await api.addMember(cardio.id, creator.id);
  await api.addMember(onc.id, creator.id);

  const samples: [string, string, string, string[], string][] = [
    ["Warfarin dosing review", "CYP2C9/VKORC1 result needs a dosing recommendation.", cardio.id, [stepTags[1]!.id, urgent.id], "High"],
    ["Clopidogrel response check", "CYP2C19 poor metaboliser flagged by the lab.", cardio.id, [stepTags[0]!.id], "Medium"],
    ["Statin myopathy risk", "SLCO1B1 variant; review current statin.", cardio.id, [stepTags[2]!.id], "Low"],
    ["BRCA panel interpretation", "Germline panel returned a variant of uncertain significance.", onc.id, [stepTags[0]!.id, followUp.id], "High"],
    ["DPYD before fluoropyrimidine", "Confirm DPYD status before chemotherapy starts.", onc.id, [stepTags[1]!.id], "High"],
  ];
  for (const [title, description, project, tags, priority] of samples) {
    await api.createCase({ title, description, project, assignee: admin.id, tags, attributes: { priority } });
  }
  await api.logout();
}
