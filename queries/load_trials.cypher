// Purpose: one Trial node per study, with the fields the hard filters and the search use.
// Params:  $rows = [{nct, title, briefSummary, phase, status, minAgeYears, maxAgeYears, sex,
//                    healthyVolunteers, conditions, criteriaCount, embedding}]
//          embedding is a list of 384 numbers; ages are null when the trial sets no limit.
// Returns: nothing

UNWIND $rows AS r
MERGE (t:Trial {nct: r.nct})
SET t.title = r.title,
    t.briefSummary = r.briefSummary,
    t.phase = r.phase,
    t.status = r.status,
    t.minAgeYears = r.minAgeYears,
    t.maxAgeYears = r.maxAgeYears,
    t.sex = r.sex,
    t.healthyVolunteers = r.healthyVolunteers,
    t.conditions = r.conditions,
    t.criteriaCount = r.criteriaCount,
    t.embedding = vector(r.embedding, 384, FLOAT32)
