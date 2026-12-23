# Sessions live in the database

Every request looks its session up in the database, so deleting a session ends access at once. A signed token that
carries its own expiry was the alternative; it can't be withdrawn before it expires.
