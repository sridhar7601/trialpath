// Purpose: candidate trials by the text route. A vector search and a full-text search over
//          the trial text, fused by reciprocal rank (weight / (60 + rank)), then the same
//          hard filters as the graph route.
// Params:  $embedding = 384 numbers for the patient's description (all-MiniLM-L6-v2)
//          $text      = the same description as search words
//          $patient   = {age, sex, ...}
//          $k         = results taken from each search; $limit = most candidates to return
// Returns: nct, score (fused), vectorRank, textRank (null when a search did not return it)

CALL () {
  MATCH (t:Trial)
  SEARCH t IN (VECTOR INDEX trial_embedding FOR $embedding LIMIT $k) SCORE AS score
  WITH t ORDER BY score DESC, t.nct
  WITH collect(t) AS ts
  UNWIND range(0, size(ts) - 1) AS rank
  RETURN ts[rank] AS t, rank AS vectorRank, null AS textRank
  UNION ALL
  MATCH (t:Trial)
  SEARCH t IN (FULLTEXT INDEX trial_text FOR $text LIMIT $k) SCORE AS score
  WITH t ORDER BY score DESC, t.nct
  WITH collect(t) AS ts
  UNWIND range(0, size(ts) - 1) AS rank
  RETURN ts[rank] AS t, null AS vectorRank, rank AS textRank
}
WITH t, min(vectorRank) AS vectorRank, min(textRank) AS textRank
WHERE t.status = 'RECRUITING'
  AND (t.minAgeYears IS NULL OR $patient.age >= t.minAgeYears)
  AND (t.maxAgeYears IS NULL OR $patient.age <= t.maxAgeYears)
  AND (t.sex = 'ALL' OR t.sex = $patient.sex)
WITH t, vectorRank, textRank,
     CASE WHEN vectorRank IS NULL THEN 0.0 ELSE 1.0 / (61 + vectorRank) END
     + CASE WHEN textRank IS NULL THEN 0.0 ELSE 1.0 / (61 + textRank) END AS score
RETURN t.nct AS nct, score, vectorRank, textRank
ORDER BY score DESC, nct
LIMIT $limit
