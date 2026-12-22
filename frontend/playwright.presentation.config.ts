import { defineConfig } from '@playwright/test';
export default defineConfig({
  testDir:'./e2e', testMatch:'presentation.spec.ts', timeout:30_000,
  use:{baseURL:'http://localhost:5176',hasTouch:true},
  webServer:[
    {command:'.venv/bin/python -m uvicorn tests.presentation_demo_app:app --port 8004',cwd:'..',
      url:'http://127.0.0.1:8004/info',reuseExistingServer:false,
      env:{ENABLE_TRACING:'false',LANGSMITH_TRACING:'false',LANGSMITH_TRACING_V2:'false'}},
    {command:'npm run dev -- --port 5176 --strictPort',url:'http://localhost:5176',reuseExistingServer:false,
      env:{BACKEND_PORT:'8004',VITE_DEV_TOKEN:'dev-token'}},
  ],
});
