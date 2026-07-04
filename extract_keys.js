const fs = require('fs');
const content = fs.readFileSync('frontend/src/routes/auth.tsx', 'utf8');
const matches = [...content.matchAll(/t\(\"auth\.([a-zA-Z0-9_]+)\",\s*\"([^\"]+)\"(?:,\s*\{[^}]+\})?\)/g)];
const keys = {};
matches.forEach(m => {
    keys[m[1]] = m[2];
});
console.log(JSON.stringify(keys, null, 2));
