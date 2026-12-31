"""Dışa aktarma cevabının biçimi."""
from datetime import UTC, datetime
from typing import Any

from conduit.api.formats import timestamp
from conduit.api.saved_searches import saved_search_values
from conduit.models.announcement import Announcement
from conduit.models.article import Article
from conduit.models.article_recommendation import ArticleRecommendation
from conduit.models.article_version import ArticleVersion
from conduit.models.comment import Comment
from conduit.models.notification import Notification
from conduit.models.question import Question
from conduit.models.typo_suggestion import TypoSuggestion
from conduit.services.exports import Export


def _optional_timestamp(value: datetime | None) -> str | None:
    return None if value is None else timestamp(value)


def _reference(slug: str, title: str) -> dict[str, str]:
    return {"slug": slug, "title": title}


def _version(version: ArticleVersion) -> dict[str, Any]:
    return {
        "savedAt": timestamp(version.saved_at),
        "title": version.title,
        "description": version.description,
        "body": version.body,
        "tagList": version.tag_list,
    }


def _poll(poll: tuple[str, list[str]] | None) -> dict[str, Any] | None:
    if poll is None:
        return None
    question, options = poll
    return {"question": question, "options": options}


def _poll_vote(question: str, option: str, slug: str, title: str) -> dict[str, Any]:
    return {"question": question, "option": option, "article": _reference(slug, title)}


def _article(article: Article, versions: list[ArticleVersion], poll: tuple[str, list[str]] | None) -> dict[str, Any]:
    return {
        "slug": article.slug,
        "title": article.title,
        "description": article.description,
        "body": article.body,
        "sources": article.sources,
        "tagList": article.tag_list,
        "series": article.series,
        "contentWarning": article.content_warning,
        "draft": article.draft,
        "publishAt": _optional_timestamp(article.publish_at),
        "commentsClosed": article.comments_closed,
        "createdAt": timestamp(article.created_at),
        "updatedAt": timestamp(article.updated_at),
        "versions": [_version(version) for version in versions],
        "poll": _poll(poll),
    }


def _comment(comment: Comment, slug: str, title: str) -> dict[str, Any]:
    return {
        "id": comment.id,
        "body": comment.body,
        "createdAt": timestamp(comment.created_at),
        "updatedAt": timestamp(comment.updated_at),
        "editedAt": _optional_timestamp(comment.edited_at),
        "hidden": comment.hidden,
        "parentId": comment.parent_id,
        "article": _reference(slug, title),
    }


def _liked_comment(comment_id: int, slug: str, title: str) -> dict[str, Any]:
    return {"id": comment_id, "article": _reference(slug, title)}


def _reaction(kind: str, slug: str, title: str) -> dict[str, Any]:
    return {"type": kind, "article": _reference(slug, title)}


def _comment_report(comment_id: int, reason: str, slug: str, title: str) -> dict[str, Any]:
    return {"commentId": comment_id, "reason": reason, "article": _reference(slug, title)}


def _notification(notification: Notification, actor: str, slug: str | None, title: str | None) -> dict[str, Any]:
    return {
        "type": notification.type,
        "actor": actor,
        "article": None if slug is None else _reference(slug, title),
        "createdAt": timestamp(notification.created_at),
        "read": notification.read,
    }


def _typo_suggestion(suggestion: TypoSuggestion, slug: str, title: str) -> dict[str, Any]:
    return {
        "original": suggestion.original,
        "correction": suggestion.correction,
        "status": suggestion.status,
        "createdAt": timestamp(suggestion.created_at),
        "article": _reference(slug, title),
    }


def _recommendation(
    recommendation: ArticleRecommendation, recipient: str, slug: str, title: str
) -> dict[str, Any]:
    return {
        "recipient": recipient,
        "note": recommendation.note,
        "createdAt": timestamp(recommendation.created_at),
        "article": _reference(slug, title),
    }


def _question(question: Question) -> dict[str, Any]:
    return {
        "body": question.body,
        "answer": question.answer,
        "createdAt": timestamp(question.created_at),
        "answeredAt": _optional_timestamp(question.answered_at),
    }


def _announcement(announcement: Announcement) -> dict[str, str]:
    return {"body": announcement.body, "createdAt": timestamp(announcement.created_at)}


def _progress(slug: str, title: str, progress: int) -> dict[str, Any]:
    return {**_reference(slug, title), "progress": progress}


def _history_entry(slug: str, title: str, author: str, read_at: datetime) -> dict[str, str]:
    return {**_reference(slug, title), "readAt": timestamp(read_at)}


def _article_note(slug: str, title: str, body: str) -> dict[str, str]:
    return {**_reference(slug, title), "body": body}


def _highlight(slug: str, title: str, text: str) -> dict[str, str]:
    return {**_reference(slug, title), "text": text}


def _reading_list(name: str, articles: list[tuple[str, str]]) -> dict[str, Any]:
    return {"name": name, "articles": [_reference(*row) for row in articles]}


def export_response(export: Export) -> dict[str, Any]:
    pinned = export.pinned_article
    return {
        "exportedAt": timestamp(datetime.now(UTC)),
        "user": {"username": export.username, "email": export.email, "bio": export.bio, "image": export.image},
        "links": export.links,
        "hideCovers": export.hide_covers,
        "notificationPreferences": export.notification_preferences,
        "articles": [
            _article(article, export.versions.get(article.id, []), export.polls.get(article.id))
            for article in export.articles
        ],
        "comments": [_comment(*row) for row in export.comments],
        "likedComments": [_liked_comment(*row) for row in export.liked_comments],
        "commentReports": [_comment_report(*row) for row in export.comment_reports],
        "favorites": [_reference(*row) for row in export.favorites],
        "reactions": [_reaction(*row) for row in export.reactions],
        "following": export.following,
        "followers": export.followers,
        "followGroups": [{"name": group.name, "authors": group.authors} for group in export.follow_groups],
        "followedTags": export.followed_tags,
        "mutedTags": export.muted_tags,
        "mutedAuthors": export.muted_authors,
        "blockedUsers": export.blocked_users,
        "notifications": [_notification(*row) for row in export.notifications],
        "readArticles": [_reference(*row) for row in export.read_articles],
        "readingHistory": [
            _history_entry(row.slug, row.title, row.username, row.read_at) for row in export.reading_history
        ],
        "keepReadingHistory": export.keep_reading_history,
        "weeklyReadingGoal": export.weekly_reading_goal,
        "readLaterArticles": [_reference(*row) for row in export.read_later_articles],
        "pinnedArticle": None if pinned is None else _reference(*pinned),
        "readingProgress": [_progress(*row) for row in export.reading_progress],
        "lists": [_reading_list(*row) for row in export.lists],
        "savedSearches": [saved_search_values(row) for row in export.saved_searches],
        "articleNotes": [_article_note(*row) for row in export.article_notes],
        "highlights": [_highlight(*row) for row in export.highlights],
        "pollVotes": [_poll_vote(*row) for row in export.poll_votes],
        "typoSuggestions": [_typo_suggestion(*row) for row in export.typo_suggestions],
        "announcements": [_announcement(item) for item in export.announcements],
        "recommendations": [_recommendation(*row) for row in export.recommendations],
        "askedQuestions": [{"author": other, **_question(item)} for other, item in export.asked_questions],
        "receivedQuestions": [{"asker": other, **_question(item)} for other, item in export.received_questions],
    }
