// Purpose: judge every criterion of the given trials against the patient:
//          MET, VIOLATED or UNKNOWN, with the patient facts that decided it.
//
//          What the patient has is first widened through the graph: a condition also counts
//          as each broader MeSH condition, a drug as each of its classes. A concept is ruled
//          out when the patient has one that CONTRADICTS it (HER2 positive vs HER2 negative).
//
//          A criterion "holds" when the patient has one of its concepts, does not hold when
//          all the patient has is a contradicting one, and for a number threshold when the
//          patient's value passes it. An inclusion must hold and an exclusion must not; a
//          denied criterion ("no prior ...") is the other way round. A number threshold is
//          stored as the requirement itself (ANC >= 1.5), so it must always hold. With no evidence either
//          way the answer is UNKNOWN, never a guess. Two more cases stay UNKNOWN instead
//          of VIOLATED: the patient has the concept but the text has a time window or a
//          hedge ("within 4 weeks", "active", "unless"), and a biomarker requirement that
//          belongs to one of several cohorts of the trial.
// Params:  $ncts    = trials to check
//          $patient = {conditionMeshIds, conceptIds, measures: {ECOG: 1, ANC: 1.8, ...}}
// Returns: nct, id, kind, category, text, state, about (concept names),
//          because (names of the patient's matching or contradicting concepts),
//          measure, operator, value, unit, actual (the patient's value), window, hedge

CALL () {
  MATCH (pc:Condition)
  WHERE pc.meshId IN $patient.conditionMeshIds
  MATCH (pc) (()-[:BROADER]->()){0,12} (:Condition)<-[:SAME_AS]-(k:Concept)
  RETURN k
  UNION
  MATCH (pk:Concept)
  WHERE pk.id IN $patient.conceptIds
  MATCH (pk) (()-[:BROADER]->()){0,6} (k:Concept)
  RETURN k
}
WITH collect(k) AS has
CALL (has) {
  UNWIND has AS h
  MATCH (h)-[:CONTRADICTS]-(k:Concept)
  WHERE NOT k IN has
  RETURN collect(DISTINCT k) AS ruledOut
}
UNWIND $ncts AS nct
MATCH (t:Trial {nct: nct})-[:HAS_CRITERION]->(c:Criterion)
OPTIONAL MATCH (c)-[:ABOUT]->(k:Concept)
WITH t, c, has, ruledOut, collect(k) AS about
WITH t, c, about,
     [k IN about WHERE k IN has | k.name] AS found,
     [k IN about WHERE k IN ruledOut | k.name] AS contradicted,
     CASE WHEN c.measure IS NULL THEN null ELSE $patient.measures[c.measure] END AS actual
WITH t, c, about, found, contradicted, actual,
     c.measure IS NOT NULL OR (c.kind = 'INCLUSION') <> coalesce(c.negated, false) AS mustHold,
     CASE
       WHEN c.measure IS NOT NULL AND actual IS NULL THEN null
       WHEN c.measure IS NOT NULL THEN
         CASE c.operator
           WHEN '<=' THEN actual <= c.value
           WHEN '<'  THEN actual <  c.value
           WHEN '>=' THEN actual >= c.value
           WHEN '>'  THEN actual >  c.value
           ELSE actual = c.value
         END
       WHEN size(found) > 0 THEN true
       WHEN size(contradicted) > 0 THEN false
       ELSE null
     END AS holds
RETURN t.nct AS nct,
       c.id AS id,
       c.kind AS kind,
       c.category AS category,
       c.text AS text,
       CASE
         WHEN holds IS NULL THEN 'UNKNOWN'
         WHEN holds = mustHold THEN 'MET'
         WHEN c.measure IS NULL AND c.hedge = 'cohort' THEN 'UNKNOWN'
         WHEN c.measure IS NULL AND size(found) > 0
              AND (c.window IS NOT NULL OR c.hedge IS NOT NULL) THEN 'UNKNOWN'
         ELSE 'VIOLATED'
       END AS state,
       [k IN about | k.name] AS about,
       CASE WHEN size(found) > 0 THEN found ELSE contradicted END AS because,
       c.measure AS measure, c.operator AS operator, c.value AS value, c.unit AS unit,
       actual, c.window AS window, c.hedge AS hedge
ORDER BY nct, id
