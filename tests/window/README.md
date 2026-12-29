Scripts that use the window like a person does, with mouse and keyboard. They need Node.js with Playwright and the
mock server; restart the server before each script, because they change its model.

    python tools/mock_window.py --port 8900 --model i4     # then: node tests/window/user1.js 8900   (and user2.js)
    python tools/mock_window.py --port 8901 --model v8     # then: node tests/window/user3.js 8901
    node tests/window/rate.js 8901                         # pictures per second of the graphs while dragging
