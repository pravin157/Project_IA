import type { NextConfig } from "next";

// Help articles are read from the deployed commit at request time. Include the
// approved Markdown snapshot (and nothing else from the repo) in the server
// trace of the routes that read it, so Vercel functions can access it.
const helpArticleContent = ["./content/help-articles/**/*"];

const nextConfig: NextConfig = {
  outputFileTracingIncludes: {
    "/dashboard/help-articles": helpArticleContent,
    "/dashboard/help-articles/**": helpArticleContent,
    "/api/admin/help-articles/**": helpArticleContent,
  },
};

export default nextConfig;
