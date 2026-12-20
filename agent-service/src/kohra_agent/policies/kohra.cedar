// Anything not permitted here is denied. infra/template.yaml deploys these same statements to
// Amazon Verified Permissions; tests/test_infra.py fails if the two drift apart.

@id("host-decides")
permit (
  principal is Kohra::Host,
  action in [Kohra::Action::"approve", Kohra::Action::"reject", Kohra::Action::"commit", Kohra::Action::"manageBookings"],
  resource
);

@id("people-operate-dashboard")
permit (
  principal,
  action in [Kohra::Action::"view", Kohra::Action::"submitDisruption", Kohra::Action::"manageDemo"],
  resource
)
when { principal is Kohra::Host || principal is Kohra::Coordinator };

@id("agent-proposes")
permit (
  principal is Kohra::Agent,
  action in [Kohra::Action::"view", Kohra::Action::"requestApproval"],
  resource
);

@id("workflow-commits-approved")
permit (
  principal is Kohra::Workflow,
  action == Kohra::Action::"commit",
  resource is Kohra::Proposal
)
when { resource.status == "APPROVED" };

// Explicit forbid: wins over any permit added later by mistake
@id("agent-never-decides")
forbid (
  principal is Kohra::Agent,
  action in [Kohra::Action::"approve", Kohra::Action::"reject", Kohra::Action::"commit", Kohra::Action::"manageBookings"],
  resource
);
