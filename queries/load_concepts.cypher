// Purpose: the concept layer: what criteria are about and what a patient can have
//          (a biomarker status, a drug or drug class, a kind of therapy, a disease, a state).
// Params:  $rows = [{id, name, kind}]   kind: condition | drug | therapy | biomarker | status
// Returns: nothing

UNWIND $rows AS r
MERGE (k:Concept {id: r.id})
SET k.name = r.name, k.kind = r.kind
