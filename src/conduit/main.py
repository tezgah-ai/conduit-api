from fastapi import FastAPI

from conduit.api import (
    announcements,
    article_reactions,
    article_recommendations,
    articles,
    comments,
    follow_groups,
    health,
    notifications,
    password_resets,
    polls,
    profiles,
    questions,
    rss,
    reading_goal,
    reading_history,
    reading_lists,
    saved_searches,
    share_links,
    sitemap,
    tags,
    test_mails,
    typo_suggestions,
    users,
    version,
)
from conduit.core.errors import ApiError, api_error_handler

API_PREFIX = "/api"

app = FastAPI(title="Conduit API")
app.add_exception_handler(ApiError, api_error_handler)
app.include_router(health.router, prefix=API_PREFIX)
app.include_router(version.router, prefix=API_PREFIX)
app.include_router(users.router, prefix=API_PREFIX)
app.include_router(reading_lists.router, prefix=API_PREFIX)
app.include_router(follow_groups.router, prefix=API_PREFIX)
app.include_router(saved_searches.router, prefix=API_PREFIX)
app.include_router(articles.router, prefix=API_PREFIX)
app.include_router(article_recommendations.router, prefix=API_PREFIX)
app.include_router(article_reactions.router, prefix=API_PREFIX)
app.include_router(reading_history.router, prefix=API_PREFIX)
app.include_router(reading_goal.router, prefix=API_PREFIX)
app.include_router(polls.router, prefix=API_PREFIX)
app.include_router(share_links.router, prefix=API_PREFIX)
app.include_router(tags.router, prefix=API_PREFIX)
app.include_router(rss.router, prefix=API_PREFIX)
app.include_router(sitemap.router, prefix=API_PREFIX)
app.include_router(comments.router, prefix=API_PREFIX)
app.include_router(typo_suggestions.router, prefix=API_PREFIX)
app.include_router(profiles.router, prefix=API_PREFIX)
app.include_router(announcements.router, prefix=API_PREFIX)
app.include_router(questions.router, prefix=API_PREFIX)
app.include_router(notifications.router, prefix=API_PREFIX)
app.include_router(password_resets.router, prefix=API_PREFIX)
app.include_router(test_mails.router, prefix=API_PREFIX)
