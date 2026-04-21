USE ms_construction;

-- Save reviewer (create if new by phone)
INSERT INTO reviewers (name, phone)
VALUES (?, ?)
ON DUPLICATE KEY UPDATE
    id = LAST_INSERT_ID(id),
    name = VALUES(name);

-- Save place for reviewer (create if new)
INSERT INTO reviewer_places (reviewer_id, place_name, location)
VALUES (?, ?, ?)
ON DUPLICATE KEY UPDATE
    id = LAST_INSERT_ID(id);

-- Save review
INSERT INTO reviews (reviewer_id, reviewer_place_id, rating, review_text)
VALUES (?, ?, ?, ?);

-- Fetch latest reviews for website
SELECT
    r.id,
    rv.name,
    rv.phone,
    rp.place_name,
    rp.location,
    r.rating,
    r.review_text,
    r.created_at
FROM reviews r
JOIN reviewers rv ON rv.id = r.reviewer_id
JOIN reviewer_places rp ON rp.id = r.reviewer_place_id
ORDER BY r.created_at DESC
LIMIT ?;
