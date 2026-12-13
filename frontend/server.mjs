import fs from "node:fs";
import https from "node:https";
import next from "next";

const dev = process.env.NODE_ENV !== "production";
const hostname = "0.0.0.0";
const port = 3000;

const app = next({ dev, hostname, port });
const handle = app.getRequestHandler();

const httpsOptions = {
  key: fs.readFileSync("./certs/local-key.pem"),
  cert: fs.readFileSync("./certs/local-cert.pem"),
};

app.prepare().then(() => {
  https
    .createServer(httpsOptions, (req, res) => {
      handle(req, res);
    })
    .listen(port, hostname, () => {
      console.log(`> Ready on https://192.168.1.141:${port}`);
    });
});
