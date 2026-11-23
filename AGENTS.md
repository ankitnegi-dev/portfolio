<!-- BEGIN:nextjs-agent-rules -->
# This is NOT the Next.js you know

This version has breaking changes APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` before writing any code. Heed deprecation notices.
<!-- END:nextjs-agent-rules -->

## Portfolio conventions
- Add a project by adding an entry to lib/projects.ts. A case study is optional via content/projects/<slug>.mdx. Icon keys must be registered in the iconMap in components/project-card.tsx.
- Never hand-edit project info in backend/context.py. It fetches /api/context from the frontend. Only PROFILE, SKILLS and ACHIEVEMENTS there are static.
- MDX case studies: no tables or numbered lists (no remark-gfm, and only h2, p, strong, ul, a and code are styled), and no raw less-than signs or curly braces in prose.
- Before finishing any change run: npx tsc --noEmit, npx eslint . --max-warnings=0, npm run build.
- Never push or amend commits unless asked. Preserve line endings and avoid whole-file reformatting.