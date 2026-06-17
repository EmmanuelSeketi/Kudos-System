from flask import Flask, request, jsonify
from datetime import datetime, timedelta
from sqlalchemy import create_engine, func
from sqlalchemy.orm import sessionmaker
from models import Base, User, Kudos, KudosCategory

# ---------------------------------------------------------------------------
# App and DB setup
# ---------------------------------------------------------------------------
app = Flask(__name__)
engine = create_engine("sqlite:///kudos.db")
Base.metadata.create_all(engine)
Session = sessionmaker(bind=engine)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
RATE_LIMIT = 5          # maximum kudos per sender per rolling window
RATE_WINDOW_HOURS = 24  # rolling window in hours
MIN_MESSAGE_LEN = 5
MAX_MESSAGE_LEN = 280
DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100
VALID_CATEGORIES = {c.value for c in KudosCategory}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def get_db():
    """Return a new database session."""
    return Session()


def paginate(query, page, per_page):
    """Apply pagination to a SQLAlchemy query and return items + metadata."""
    per_page = min(per_page, MAX_PAGE_SIZE)
    total = query.count()
    items = query.offset((page - 1) * per_page).limit(per_page).all()
    return items, {
        "page": page,
        "per_page": per_page,
        "total": total,
        "total_pages": max(1, -(-total // per_page)),  # ceiling division
    }


def check_rate_limit(db, sender_id):
    """Return True if the sender has NOT exceeded the rate limit."""
    window_start = datetime.utcnow() - timedelta(hours=RATE_WINDOW_HOURS)
    count = (
        db.query(func.count(Kudos.id))
        .filter(Kudos.sender_id == sender_id, Kudos.created_at >= window_start)
        .scalar()
    )
    return count < RATE_LIMIT


def seconds_until_reset(db, sender_id):
    """Return seconds remaining until the oldest in-window kudos ages out."""
    window_start = datetime.utcnow() - timedelta(hours=RATE_WINDOW_HOURS)
    oldest = (
        db.query(Kudos.created_at)
        .filter(Kudos.sender_id == sender_id, Kudos.created_at >= window_start)
        .order_by(Kudos.created_at.asc())
        .first()
    )
    if oldest:
        reset_at = oldest[0] + timedelta(hours=RATE_WINDOW_HOURS)
        delta = (reset_at - datetime.utcnow()).total_seconds()
        return max(0, int(delta))
    return 0


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route('/kudos', methods=['POST'])
def submit_kudos():
    """
    Submit a new kudos entry.

    Expected JSON body:
        sender_id    (int)  required
        recipient_id (int)  required
        message      (str)  required, 5-280 chars
        category     (str)  required, one of KudosCategory values
    """
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"error": "Request body must be valid JSON."}), 400

    # Required field check
    required = ["sender_id", "recipient_id", "message", "category"]
    missing = [f for f in required if f not in data]
    if missing:
        return jsonify({"error": f"Missing required fields: {', '.join(missing)}"}), 400

    sender_id = data["sender_id"]
    recipient_id = data["recipient_id"]
    message = str(data["message"]).strip()
    category = data["category"]

    # Self-kudos check
    if sender_id == recipient_id:
        return jsonify({"error": "You cannot send kudos to yourself."}), 422

    # Message length validation
    if not (MIN_MESSAGE_LEN <= len(message) <= MAX_MESSAGE_LEN):
        return jsonify({
            "error": f"Message must be between {MIN_MESSAGE_LEN} and {MAX_MESSAGE_LEN} characters."
        }), 400

    # Category validation
    if category not in VALID_CATEGORIES:
        return jsonify({
            "error": f"Invalid category. Must be one of: {', '.join(sorted(VALID_CATEGORIES))}."
        }), 400

    db = get_db()
    try:
        # User existence checks
        sender = db.query(User).filter_by(id=sender_id).first()
        if not sender:
            return jsonify({"error": "Sender not found."}), 400

        recipient = db.query(User).filter_by(id=recipient_id).first()
        if not recipient:
            return jsonify({"error": "Recipient not found."}), 400

        # Rate limit check
        if not check_rate_limit(db, sender_id):
            retry_after = seconds_until_reset(db, sender_id)
            response = jsonify({
                "error": f"Rate limit exceeded. You may send {RATE_LIMIT} kudos per {RATE_WINDOW_HOURS} hours."
            })
            response.headers["Retry-After"] = str(retry_after)
            return response, 429

        kudos = Kudos(
            sender_id=sender_id,
            recipient_id=recipient_id,
            message=message,
            category=KudosCategory(category),
        )
        db.add(kudos)
        db.commit()
        db.refresh(kudos)

        return jsonify({"status": "success", "kudos_id": kudos.id}), 201

    except Exception as e:
        db.rollback()
        return jsonify({"error": "An internal error occurred.", "detail": str(e)}), 500
    finally:
        db.close()


@app.route('/kudos/recent', methods=['GET'])
def get_kudos():
    """
    Retrieve a paginated feed of visible kudos.

    Query parameters:
        page         (int, default 1)
        per_page     (int, default 20, max 100)
        recipient_id (int, optional) filter by recipient
        category     (str, optional) filter by category
    """
    try:
        page = int(request.args.get("page", 1))
        per_page = int(request.args.get("per_page", DEFAULT_PAGE_SIZE))
        recipient_id = request.args.get("recipient_id", type=int)
        category = request.args.get("category")
    except ValueError:
        return jsonify({"error": "Invalid pagination parameters."}), 400

    if page < 1:
        page = 1

    if category and category not in VALID_CATEGORIES:
        return jsonify({
            "error": f"Invalid category. Must be one of: {', '.join(sorted(VALID_CATEGORIES))}."
        }), 400

    db = get_db()
    try:
        query = (
            db.query(Kudos)
            .filter(Kudos.is_visible == True)
            .order_by(Kudos.created_at.desc())
        )

        if recipient_id:
            query = query.filter(Kudos.recipient_id == recipient_id)

        if category:
            query = query.filter(Kudos.category == KudosCategory(category))

        items, pagination = paginate(query, page, per_page)

        return jsonify({
            "kudos": [k.to_dict() for k in items],
            "pagination": pagination,
        }), 200

    except Exception as e:
        return jsonify({"error": "An internal error occurred.", "detail": str(e)}), 500
    finally:
        db.close()


@app.route('/admin/kudos/<int:id>/visibility', methods=['PATCH'])
def toggle_visibility(id):
    """
    Toggle the is_visible flag on a kudos record. Admin only.

    Expected JSON body:
        admin_id   (int)  required
        is_visible (bool) required
    """
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"error": "Request body must be valid JSON."}), 400

    required = ["admin_id", "is_visible"]
    missing = [f for f in required if f not in data]
    if missing:
        return jsonify({"error": f"Missing required fields: {', '.join(missing)}"}), 400

    admin_id = data["admin_id"]
    new_visibility = bool(data["is_visible"])

    db = get_db()
    try:
        admin = db.query(User).filter_by(id=admin_id).first()
        if not admin or not admin.is_admin:
            return jsonify({"error": "Forbidden. Admin access required."}), 403

        kudos = db.query(Kudos).filter_by(id=id).first()
        if not kudos:
            return jsonify({"error": f"Kudos with id {id} not found."}), 404

        kudos.is_visible = new_visibility
        if not new_visibility:
            kudos.hidden_by = admin_id
            kudos.hidden_at = datetime.utcnow()
        else:
            kudos.hidden_by = None
            kudos.hidden_at = None

        db.commit()

        return jsonify({
            "status": "updated",
            "kudos_id": kudos.id,
            "is_visible": kudos.is_visible,
        }), 200

    except Exception as e:
        db.rollback()
        return jsonify({"error": "An internal error occurred.", "detail": str(e)}), 500
    finally:
        db.close()


@app.route('/kudos/stats', methods=['GET'])
def get_kudos_stats():
    """
    Return kudos sent/received counts and category breakdown for a user.

    Query parameters:
        user_id (int) required
    """
    user_id = request.args.get("user_id", type=int)
    if not user_id:
        return jsonify({"error": "user_id query parameter is required."}), 400

    db = get_db()
    try:
        user = db.query(User).filter_by(id=user_id).first()
        if not user:
            return jsonify({"error": "User not found."}), 404

        kudos_received = (
            db.query(func.count(Kudos.id))
            .filter(Kudos.recipient_id == user_id, Kudos.is_visible == True)
            .scalar()
        )
        kudos_sent = (
            db.query(func.count(Kudos.id))
            .filter(Kudos.sender_id == user_id)
            .scalar()
        )

        breakdown_rows = (
            db.query(Kudos.category, func.count(Kudos.id))
            .filter(Kudos.recipient_id == user_id, Kudos.is_visible == True)
            .group_by(Kudos.category)
            .all()
        )
        breakdown = {row[0].value: row[1] for row in breakdown_rows}

        return jsonify({
            "user_id": user_id,
            "kudos_received": kudos_received,
            "kudos_sent": kudos_sent,
            "breakdown_by_category": breakdown,
        }), 200

    except Exception as e:
        return jsonify({"error": "An internal error occurred.", "detail": str(e)}), 500
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
if __name__ == '__main__':
    app.run(debug=True)