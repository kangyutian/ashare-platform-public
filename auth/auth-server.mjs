import { createHmac, randomBytes, scryptSync, timingSafeEqual } from "node:crypto";
import { createServer } from "node:http";
import { readFileSync } from "node:fs";

const PORT = Number(process.env.AUTH_PORT ?? 8787);
const USERS_FILE = process.env.AUTH_USERS_FILE ?? "/opt/a-share-workbench-auth/users.json";
const TOKEN_SECRET = process.env.AUTH_TOKEN_SECRET ?? "";
const TOKEN_TTL_SECONDS = Number(process.env.AUTH_TOKEN_TTL_SECONDS ?? 60 * 60 * 24 * 7);

function jsonResponse(response, status, payload) {
  response.writeHead(status, {
    "Cache-Control": "no-store",
    "Content-Type": "application/json; charset=utf-8",
  });
  response.end(JSON.stringify(payload));
}

function readJsonBody(request) {
  return new Promise((resolve, reject) => {
    let body = "";
    request.on("data", (chunk) => {
      body += chunk;
      if (body.length > 16_384) {
        reject(new Error("请求体过大"));
        request.destroy();
      }
    });
    request.on("end", () => {
      try {
        resolve(body ? JSON.parse(body) : {});
      } catch {
        reject(new Error("JSON 格式错误"));
      }
    });
    request.on("error", reject);
  });
}

function base64url(value) {
  return Buffer.from(value).toString("base64url");
}

function signPayload(payload) {
  if (!TOKEN_SECRET) {
    throw new Error("AUTH_TOKEN_SECRET 未配置");
  }

  const encodedPayload = base64url(JSON.stringify(payload));
  const signature = createHmac("sha256", TOKEN_SECRET).update(encodedPayload).digest("base64url");

  return `${encodedPayload}.${signature}`;
}

function verifyToken(token) {
  if (!TOKEN_SECRET || !token.includes(".")) {
    return null;
  }

  const [encodedPayload, signature] = token.split(".");
  const expected = createHmac("sha256", TOKEN_SECRET).update(encodedPayload).digest("base64url");
  const signatureBuffer = Buffer.from(signature);
  const expectedBuffer = Buffer.from(expected);

  if (signatureBuffer.length !== expectedBuffer.length || !timingSafeEqual(signatureBuffer, expectedBuffer)) {
    return null;
  }

  const payload = JSON.parse(Buffer.from(encodedPayload, "base64url").toString("utf8"));

  return payload.exp > Math.floor(Date.now() / 1000) ? payload : null;
}

function getUsers() {
  const payload = JSON.parse(readFileSync(USERS_FILE, "utf8"));
  return Array.isArray(payload.users) ? payload.users : [];
}

function safeEqualText(left, right) {
  const leftBuffer = Buffer.from(left);
  const rightBuffer = Buffer.from(right);

  return leftBuffer.length === rightBuffer.length && timingSafeEqual(leftBuffer, rightBuffer);
}

function findValidUser(username, password) {
  const users = getUsers();
  const user = users.find((item) => item.username === username && item.enabled !== false);

  if (!user?.passwordHash) {
    return null;
  }

  const expectedHash = scryptSync(password, user.salt, 64).toString("hex");

  return safeEqualText(expectedHash, user.passwordHash) ? user : null;
}

function publicUser(user) {
  return {
    displayName: user.displayName || user.username,
    username: user.username,
  };
}

async function handleLogin(request, response) {
  try {
    const body = await readJsonBody(request);
    const username = String(body.username ?? "").trim();
    const password = String(body.password ?? "");

    if (!username || !password) {
      jsonResponse(response, 400, { message: "请填写用户名和密码" });
      return;
    }

    const user = findValidUser(username, password);

    if (!user) {
      jsonResponse(response, 401, { message: "用户名或密码错误" });
      return;
    }

    const exp = Math.floor(Date.now() / 1000) + TOKEN_TTL_SECONDS;
    const sessionUser = publicUser(user);
    const token = signPayload({ exp, nonce: randomBytes(8).toString("hex"), user: sessionUser });

    jsonResponse(response, 200, { token, user: sessionUser });
  } catch (error) {
    jsonResponse(response, 500, { message: error instanceof Error ? error.message : "登录服务异常" });
  }
}

function handleMe(request, response) {
  const authHeader = request.headers.authorization ?? "";
  const token = authHeader.startsWith("Bearer ") ? authHeader.slice(7) : "";
  const payload = verifyToken(token);

  if (!payload) {
    jsonResponse(response, 401, { message: "登录已失效" });
    return;
  }

  jsonResponse(response, 200, { user: payload.user });
}

createServer((request, response) => {
  const url = new URL(request.url ?? "/", "http://127.0.0.1");

  if (request.method === "GET" && url.pathname === "/api/auth/health") {
    jsonResponse(response, 200, { ok: true });
    return;
  }

  if (request.method === "POST" && url.pathname === "/api/auth/login") {
    void handleLogin(request, response);
    return;
  }

  if (request.method === "GET" && url.pathname === "/api/auth/me") {
    handleMe(request, response);
    return;
  }

  jsonResponse(response, 404, { message: "Not found" });
}).listen(PORT, "127.0.0.1", () => {
  console.log(`auth server listening on 127.0.0.1:${PORT}`);
});
