// Purpose: the atomic eligibility criteria of a trial. `text` is the exact bullet from
//          ClinicalTrials.gov. A criterion with a `measure` is a number threshold
//          (ECOG <= 1); `window` and `hedge` mark what the parser could not judge.
// Params:  $rows = [{nct, id, kind, category, text, negated, measure, operator, value,
//                    unit, window, hedge}]
// Returns: nothing

UNWIND $rows AS r
MATCH (t:Trial {nct: r.nct})
MERGE (c:Criterion {id: r.id})
SET c.kind = r.kind,
    c.category = r.category,
    c.text = r.text,
    c.negated = r.negated,
    c.measure = r.measure,
    c.operator = r.operator,
    c.value = r.value,
    c.unit = r.unit,
    c.window = r.window,
    c.hedge = r.hedge
MERGE (t)-[:HAS_CRITERION]->(c)
