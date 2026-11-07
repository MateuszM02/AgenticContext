// SessionStart hook: stdout becomes session context.
const fs = require('fs');
const path = require('path');

process.stdout.write(fs.readFileSync(path.join(__dirname, '..', 'context', 'global-rules.md'), 'utf8'));
