module std.http_sync

from std.http.blocking import Client, Message, Request, Response, bytes, delete, file, get, head, html, json
from std.http.blocking import patch, post, put, redirect, request, serve, stream, text
from std.http.wire import Headers, HttpError, HttpReason

export Headers, HttpError, HttpReason, Message, Request, Response
export bytes, file, html, json, redirect, serve, stream, text
export Client, delete, get, head, patch, post, put, request
