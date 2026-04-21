/**
 * Reviews API (Node.js + Express + MySQL2)
 * Endpoints:
 *   GET  /api/reviews
 *   POST /api/reviews
 */

let express;
let mysql;
let cors;
try {
    express = require("express");
    mysql = require("mysql2/promise");
    cors = require("cors");
} catch (error) {
    console.error("Missing Node dependencies for reviews-api.js.");
    console.error("Run these commands in ms/backend:");
    console.error("  npm install");
    console.error("  npm run start");
    process.exit(1);
}

const app = express();
app.use(cors());
app.use(express.json({ limit: "2mb" }));

const pool = mysql.createPool({
    host: process.env.DB_HOST || "127.0.0.1",
    user: process.env.DB_USER || "root",
    password: process.env.DB_PASSWORD || "",
    database: process.env.DB_NAME || "ms_construction",
    waitForConnections: true,
    connectionLimit: 10
});

app.get("/api/reviews", async (_req, res) => {
    try {
        const [rows] = await pool.query(
            `SELECT r.id, rv.name, rp.place_name, rp.location, r.rating, r.review_text, r.created_at
             FROM reviews r
             JOIN reviewers rv ON rv.id = r.reviewer_id
             JOIN reviewer_places rp ON rp.id = r.reviewer_place_id
             ORDER BY r.created_at DESC
             LIMIT 30`
        );
        res.json({ reviews: rows });
    } catch (error) {
        res.status(500).json({ error: "Failed to fetch reviews" });
    }
});

app.post("/api/reviews", async (req, res) => {
    const { name, phone, place_name, location, rating, review_text } = req.body || {};

    if (!name || !phone || !place_name || !location || !review_text || !Number.isInteger(rating) || rating < 1 || rating > 5) {
        return res.status(400).json({ error: "Invalid payload" });
    }

    const connection = await pool.getConnection();
    try {
        await connection.beginTransaction();

        const [reviewerResult] = await connection.query(
            `INSERT INTO reviewers (name, phone)
             VALUES (?, ?)
             ON DUPLICATE KEY UPDATE
                 id = LAST_INSERT_ID(id),
                 name = VALUES(name)`,
            [name, phone]
        );
        const reviewerId = reviewerResult.insertId;

        const [placeResult] = await connection.query(
            `INSERT INTO reviewer_places (reviewer_id, place_name, location)
             VALUES (?, ?, ?)
             ON DUPLICATE KEY UPDATE
                 id = LAST_INSERT_ID(id)`,
            [reviewerId, place_name, location]
        );
        const placeId = placeResult.insertId;

        const [reviewResult] = await connection.query(
            `INSERT INTO reviews (reviewer_id, reviewer_place_id, rating, review_text)
             VALUES (?, ?, ?, ?)`,
            [reviewerId, placeId, rating, review_text]
        );

        await connection.commit();
        return res.status(201).json({ id: reviewResult.insertId, message: "Review saved" });
    } catch (error) {
        await connection.rollback();
        return res.status(500).json({ error: "Failed to save review" });
    } finally {
        connection.release();
    }
});

const port = Number(process.env.PORT || 4000);
app.listen(port, () => {
    console.log(`Reviews API running on http://localhost:${port}`);
});
