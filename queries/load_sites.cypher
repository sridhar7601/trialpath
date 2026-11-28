// Purpose: trial sites with their coordinates. A site without coordinates has no location.
// Params:  $rows = [{id, facility, city, state, country, latitude, longitude}]
// Returns: nothing

UNWIND $rows AS r
MERGE (s:Site {id: r.id})
SET s.facility = r.facility,
    s.city = r.city,
    s.state = r.state,
    s.country = r.country,
    s.location = CASE WHEN r.latitude IS NULL THEN null
                      ELSE point({latitude: r.latitude, longitude: r.longitude}) END
