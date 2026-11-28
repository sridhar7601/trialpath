// Purpose: the curated concept hierarchy: pembrolizumab is a PD-1/PD-L1 inhibitor, which
//          is an immunotherapy; KRAS G12C mutated is KRAS mutated.
// Params:  $rows = [{child, parent}]  (Concept IDs)
// Returns: nothing

UNWIND $rows AS r
MATCH (child:Concept {id: r.child})
MATCH (parent:Concept {id: r.parent})
MERGE (child)-[:BROADER]->(parent)
