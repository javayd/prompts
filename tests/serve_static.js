'use strict';
/* 零依赖静态服务器：node tests/serve_static.js [port]（默认 8137） */
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');

const STUDIO = path.resolve(__dirname, '..', 'studio');
const PORT = Number(process.argv[2] || process.env.PORT || 8137);
const TYPES = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.bin': 'application/octet-stream',
  '.css': 'text/css; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.ico': 'image/x-icon',
};

const server = http.createServer((req, res) => {
  let pathname;
  try {
    pathname = decodeURIComponent(new URL(req.url, 'http://localhost').pathname);
  } catch (e) {
    res.writeHead(400);
    return res.end('bad request');
  }
  if (pathname === '/' || pathname === '/studio') {
    res.writeHead(302, { Location: '/studio/' });
    return res.end();
  }
  if (!pathname.startsWith('/studio/')) {
    res.writeHead(404);
    return res.end('not found');
  }
  const rel = pathname.slice('/studio/'.length) || 'index.html';
  const target = path.resolve(STUDIO, rel);
  if (target !== STUDIO && !target.startsWith(STUDIO + path.sep)) {
    res.writeHead(404);
    return res.end('not found');
  }
  fs.stat(target, (err, stat) => {
    if (err || !stat.isFile()) {
      res.writeHead(404);
      return res.end('not found');
    }
    res.writeHead(200, {
      'Content-Type': TYPES[path.extname(target)] || 'application/octet-stream',
      'Content-Length': stat.size,
      'Cache-Control': 'no-cache',
    });
    fs.createReadStream(target).pipe(res);
  });
});

server.listen(PORT, '127.0.0.1', () => {
  console.log('静态工作台：http://127.0.0.1:' + PORT + '/studio/');
});
