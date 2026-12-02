from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response
from sqlalchemy import func, select

from cinema.database import Database
from cinema.models.base import utcnow
from cinema.models.interactions import (
    Comment,
    CommentLike,
    Favorite,
    MovieReaction,
    Notification,
    Rating,
)
from cinema.routes.accounts import CurrentUser
from cinema.routes.catalog import Filters, PositiveID
from cinema.schemas.catalog import MoviePage
from cinema.schemas.interactions import (
    CommentDetails,
    CommentInput,
    Engagement,
    NotificationDetails,
    RatingInput,
    ReactionInput,
)
from cinema.services.catalog import find_movies, require_movie

router = APIRouter(tags=["Movie interactions"])
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=1_000_000)]


def notify(db: Database, comment: Comment, actor_id: int, kind: str) -> None:
    if comment.user_id != actor_id:
        db.add(Notification(
            user_id=comment.user_id, actor_id=actor_id, movie_id=comment.movie_id,
            comment_id=comment.id, kind=kind,
        ))


@router.get("/movies/{movie_id}/engagement")
def engagement(movie_id: PositiveID, db: Database) -> Engagement:
    """Return reaction totals and the average of user ratings on a ten-point scale."""
    require_movie(db, movie_id)
    reactions = dict(db.execute(select(
        MovieReaction.is_like, func.count(),
    ).where(MovieReaction.movie_id == movie_id).group_by(MovieReaction.is_like)).all())
    average, count = db.execute(select(func.avg(Rating.score), func.count()).where(
        Rating.movie_id == movie_id,
    )).one()
    return Engagement(
        likes=reactions.get(True, 0), dislikes=reactions.get(False, 0),
        average_rating=average, rating_count=count,
    )


@router.put("/movies/{movie_id}/reaction", status_code=204)
def react(movie_id: PositiveID, body: ReactionInput, user: CurrentUser, db: Database):
    """Set or replace your like or dislike for a movie."""
    require_movie(db, movie_id, lock=True)
    record = db.get(MovieReaction, (movie_id, user.id))
    if record is None:
        record = MovieReaction(movie_id=movie_id, user_id=user.id)
        db.add(record)
    record.is_like = body.reaction == "like"
    db.commit()
    return Response(status_code=204)


@router.delete("/movies/{movie_id}/reaction", status_code=204)
def remove_reaction(movie_id: PositiveID, user: CurrentUser, db: Database):
    """Remove your movie reaction if present."""
    require_movie(db, movie_id, lock=True)
    if record := db.get(MovieReaction, (movie_id, user.id)):
        db.delete(record)
        db.commit()
    return Response(status_code=204)


@router.put("/movies/{movie_id}/rating", status_code=204)
def rate(movie_id: PositiveID, body: RatingInput, user: CurrentUser, db: Database):
    """Set or replace your movie rating, from 1 to 10."""
    require_movie(db, movie_id, lock=True)
    record = db.get(Rating, (movie_id, user.id))
    if record is None:
        record = Rating(movie_id=movie_id, user_id=user.id)
        db.add(record)
    record.score = body.score
    db.commit()
    return Response(status_code=204)


@router.get("/favorites")
def favorites(db: Database, user: CurrentUser, filters: Filters) -> MoviePage:
    """Browse your favorite movies with the same options as the public catalog."""
    return find_movies(db, filters, movie_ids=select(Favorite.movie_id).where(Favorite.user_id == user.id))


@router.put("/favorites/{movie_id}", status_code=204)
def add_favorite(movie_id: PositiveID, user: CurrentUser, db: Database):
    """Add a movie to your favorites. Repeating the request has no effect."""
    require_movie(db, movie_id, lock=True)
    if db.get(Favorite, (user.id, movie_id)) is None:
        db.add(Favorite(user_id=user.id, movie_id=movie_id))
        db.commit()
    return Response(status_code=204)


@router.delete("/favorites/{movie_id}", status_code=204)
def remove_favorite(movie_id: PositiveID, user: CurrentUser, db: Database):
    """Remove a movie from your favorites."""
    require_movie(db, movie_id, lock=True)
    if record := db.get(Favorite, (user.id, movie_id)):
        db.delete(record)
        db.commit()
    return Response(status_code=204)


@router.get("/movies/{movie_id}/comments")
def comments(movie_id: PositiveID, db: Database, limit: Limit = 20, offset: Offset = 0) -> list[CommentDetails]:
    """List a movie's comments and replies in creation order."""
    require_movie(db, movie_id)
    rows = db.execute(select(Comment, func.count(CommentLike.user_id)).outerjoin(
        CommentLike, CommentLike.comment_id == Comment.id,
    ).where(Comment.movie_id == movie_id).group_by(Comment.id).order_by(Comment.id).limit(limit).offset(offset))
    return [CommentDetails.model_validate(row).model_copy(update={"likes": likes}) for row, likes in rows]


@router.post("/movies/{movie_id}/comments", status_code=201)
def write_comment(movie_id: PositiveID, body: CommentInput, user: CurrentUser, db: Database) -> CommentDetails:
    """Post a comment or reply to a comment on the same movie."""
    require_movie(db, movie_id, lock=True)
    parent = db.get(Comment, body.parent_id) if body.parent_id is not None else None
    if body.parent_id is not None and (parent is None or parent.movie_id != movie_id):
        raise HTTPException(404, "Parent comment not found on this movie")
    record = Comment(movie_id=movie_id, user_id=user.id, **body.model_dump())
    db.add(record)
    if parent:
        notify(db, parent, user.id, "reply")
    db.commit()
    return CommentDetails.model_validate(record)


@router.put("/comments/{comment_id}/like", status_code=204)
def like_comment(comment_id: PositiveID, user: CurrentUser, db: Database):
    """Like a comment and notify its author once per like."""
    comment = db.scalar(select(Comment).where(Comment.id == comment_id).with_for_update())
    if comment is None:
        raise HTTPException(404, "Comment not found")
    if db.get(CommentLike, (comment_id, user.id)) is None:
        db.add(CommentLike(comment_id=comment_id, user_id=user.id))
        notify(db, comment, user.id, "like")
        db.commit()
    return Response(status_code=204)


@router.delete("/comments/{comment_id}/like", status_code=204)
def unlike_comment(comment_id: PositiveID, user: CurrentUser, db: Database):
    """Remove your like from a comment."""
    if record := db.get(CommentLike, (comment_id, user.id)):
        db.delete(record)
        db.commit()
    return Response(status_code=204)


@router.get("/notifications")
def notifications(
    user: CurrentUser, db: Database, unread: bool = False, limit: Limit = 20, offset: Offset = 0,
) -> list[NotificationDetails]:
    """List your comment notifications, newest first, with an optional unread filter."""
    query = select(Notification).where(Notification.user_id == user.id)
    if unread:
        query = query.where(Notification.read_at.is_(None))
    return list(db.scalars(query.order_by(Notification.id.desc()).limit(limit).offset(offset)))


@router.patch("/notifications/{notification_id}", status_code=204)
def mark_notification_read(notification_id: PositiveID, user: CurrentUser, db: Database):
    """Mark one of your notifications as read."""
    notification = db.scalar(select(Notification).where(
        Notification.id == notification_id, Notification.user_id == user.id,
    ))
    if notification is None:
        raise HTTPException(404, "Notification not found")
    if notification.read_at is None:
        notification.read_at = utcnow()
        db.commit()
    return Response(status_code=204)
