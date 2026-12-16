//! Public accounting API, using invented receipts only.
use discovery::budget::{limits, Budget, Meter};
use discovery::json::{obj, Value as V};

fn claim(budget: &mut Budget, kind: &str) -> V {
    let hold = budget.hold(kind, 0).unwrap();
    let request = obj([
        ("action", kind.into()),
        ("kind", kind.into()),
        ("payload", obj([])),
        ("retry_of", V::Null),
        ("hold", hold.clone()),
    ]);
    budget.reserve(&request, 0).unwrap();
    budget.claim(kind).unwrap();
    hold
}

fn interval() -> V {
    obj([
        ("tokens", 0.into()),
        ("cost", 0.into()),
        ("data_bytes", 0.into()),
        ("memory_bytes", 123.into()),
        ("wall_seconds", 1.into()),
        ("cpu_seconds", 1.into()),
        ("gpu_seconds", 0.into()),
    ])
}

#[test]
fn exact_host_ceiling_leaves_no_plannable_turns() {
    for resource in ["wall_seconds", "cpu_seconds", "memory_bytes"] {
        let mut caps = limits();
        caps[resource] = interval()[resource].clone();
        let mut budget = Budget::new(&caps).unwrap();
        assert!(budget.turns_left(0) > 0);
        claim(&mut budget, "setup");
        let receipt = obj([
            ("action", "setup".into()),
            ("result", obj([("data_bytes", 0.into())])),
            ("usage", interval()),
        ]);
        budget.settle(&receipt).unwrap();
        // A receipt exactly at its limit is valid, but no more work may start.
        assert!(!budget.exhausted());
        assert!(budget.hold("provider", 0).is_err());
        assert_eq!(budget.turns_left(1), 0, "{resource}");
    }
}

#[test]
fn completed_interval_cannot_authorize_another_dispatch() {
    let meter = Meter::start().unwrap();
    meter.overhead().unwrap();
    assert!(meter.expired(&limits()));
    assert!(meter.overhead().is_err());
}

#[test]
fn pending_tool_preserves_a_single_earlier_bill_and_its_own_hold() {
    let mut budget = Budget::default();
    claim(&mut budget, "provider");
    let mut usage = interval();
    usage["tokens"] = 3.into();
    usage["cost"] = 2.into();
    usage["data_bytes"] = 100.into();
    let tokens = obj([
        ("input_tokens", 2.into()),
        ("output_tokens", 1.into()),
        ("cached_tokens", 1.into()),
        ("reasoning_tokens", 1.into()),
    ]);
    let receipt = obj([
        ("action", "provider".into()),
        ("result", obj([
            ("action_id", "provider".into()),
            ("status", "ok".into()),
            ("tokens", 3.into()),
            ("cost", 2.into()),
            ("bytes", 100.into()),
            ("transport", obj([("retry_of", V::Null), ("usage", tokens.clone())])),
        ])),
        ("usage", usage),
    ]);
    budget.settle(&receipt).unwrap();
    let hold = claim(&mut budget, "tool");
    budget.cancel("tool").unwrap();
    budget.overhead(&interval()).unwrap();
    for _ in 0..2 {
        budget.settle(&receipt).unwrap();
        let account = budget.accounting();
        assert_eq!(account["claims"], V::Int(2));
        assert_eq!(account["attempts"], V::Int(1));
        assert_eq!(account["receipts"], V::Int(1));
        assert_eq!(account["observed_usage"], tokens);
        assert_eq!(account["outstanding"]["hold"], hold);
        assert_eq!(account["outstanding"]["kind"], V::from("tool"));
        assert!(account["total_tokens"].is_null() && account["total_cost"].is_null());
        assert_eq!(budget.observed()["cost"], V::Int(2));
        assert_eq!(budget.observed()["wall_seconds"], V::Int(2));
        assert_eq!(budget.observed()["memory_bytes"], V::Int(123));
        assert!(budget.hold("retry", 0).is_err());
    }
}
