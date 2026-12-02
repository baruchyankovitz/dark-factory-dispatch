# Dispatch service, stage 4

Build and start (from this folder):

```
docker build -t dispatch-stage-4 . && docker run --rm -p 8080:8080 -e PORT=8080 -v dispatch-data:/data dispatch-stage-4
```

State is kept in SQLite under `/data` (WAL, full fsync before each response), so it
survives a restart or kill -9 of the container when `/data` is kept (a volume, or the
same container restarted). Without `-v` the data lives in the container's own disk layer,
which also survives `docker restart`.

Local run without Docker: `pip install -r requirements.txt && DATA_DIR=/tmp/d PORT=8080 python -m dispatch_service.main`.

Layout: `dispatch_service/policy.py` is the decision module (the stage-4 starting policy: the stage-3 plan of stops per courier, with two-restaurant orders, cancellations, offline couriers and undo);
`eta.py` delivery estimates, `geo.py` traffic arithmetic;
`state.py` holds the state, `engine.py` the operations on it, `reads.py` the views, `console.html` the operations console, `app.py` the HTTP layer, `store.py` durable storage.
