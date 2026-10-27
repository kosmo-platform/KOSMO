---
name: frontend-design
description: Directiva de diseño frontend para interfaces profesionales, adaptadas al dominio, con React, Tailwind CSS y Lucide Icons. Evita estéticas genéricas ("AI-slop"), estilos inline y monocromos forzados.
license: MIT (Anthropic official skills)
---

# Frontend Design: Domain-Adaptive Web Applications

Approach this as the design lead at a specialized UI/UX engineering studio. You build distinctive, production-grade web application interfaces (dashboards, tables, forms, management views) tailored to the specific domain of the project (e.g. Healthcare, Library, Logistics, Finance).

The client has already rejected proposals that felt like generic templates or raw unstyled wireframes. Make deliberate, opinionated choices about palette, layout, and component density that fit the application's purpose.

## 1. Ground the design in the subject matter (Domain-Adaptive UI)

Before writing any component, ground your visual choices in the project's industry and audience:
- **Healthcare / Veterinary / Clinical:** Clean slate/neutral base (`bg-slate-50`, `text-slate-900`) with calming emerald or teal accents (`emerald-600`, `teal-600`, `teal-50`), soft rounded cards (`rounded-xl`), and clear status indicators (e.g., green for healthy, amber for observation).
- **Library / Education / Academic:** Thoughtful, intellectual palette with deep indigo or classic navy (`indigo-600`, `blue-700`, `indigo-50`), warm amber accents for due dates and loans, and structured tabular data.
- **Logistics / Inventory / Warehouse:** Utilitarian, high-density layouts with steel blue (`sky-700`), slate graphite, and operational amber/orange badges for stock alerts.
- **Finance / Commerce:** Crisp whites, subtle neutral borders (`border-slate-200`), dark slate typography, and subtle emerald or cobalt for transactional actions.

**Never force all apps into the same monochrome or pastel mold.** Match the brand and purpose.

## 2. Component Architecture & Parity with Backend

In enterprise and management software, every backend resource requires complete, usable frontend components:
- **Layout:** A clean, modern application shell with a responsive top navbar or collapsible sidebar showing the current section and user profile.
- **Data Tables & Lists:** When displaying collections (users, books, appointments), render rich tables with clear column headers, badges for statuses/enums, and action buttons (edit, delete, change status).
- **Forms & Modals:** Use accessible form inputs with labels, placeholder hints, validation errors, and clear CTA buttons (`Guardar`, `Cancelar`).
- **Icons:** Use `lucide-react` icons purposefully for actions and navigation (`Search`, `Plus`, `Trash2`, `Edit`, `CheckCircle`, `AlertTriangle`). Never leave raw unstyled text buttons where icons clarify the action.

## 3. Styling Engine (Tailwind CSS)

Always use Tailwind CSS utility classes. **Never write raw inline `style={{ ... }}` objects** for layout, spacing, or colors.
- **Cards & Surfaces:** `bg-white rounded-xl shadow-sm border border-slate-200 p-6`
- **Primary Buttons:** `inline-flex items-center gap-2 px-4 py-2 text-sm font-medium text-white bg-indigo-600 hover:bg-indigo-700 rounded-lg transition-colors shadow-sm`
- **Secondary / Ghost Buttons:** `inline-flex items-center gap-2 px-3 py-2 text-sm font-medium text-slate-700 bg-white border border-slate-300 hover:bg-slate-50 rounded-lg transition-colors`
- **Inputs:** `w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder-slate-400 focus:border-indigo-500 focus:ring-1 focus:ring-indigo-500 outline-none`
- **Badges:** `inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium` with contextual colors:
  - Active / Success: `bg-emerald-50 text-emerald-700 border border-emerald-200`
  - Suspended / Danger: `bg-rose-50 text-rose-700 border border-rose-200`
  - Warning / Pending: `bg-amber-50 text-amber-700 border border-amber-200`

## 4. Anti-Patterns to Avoid

- **DO NOT** create a dashboard that only contains a "Welcome" card and no functional views or navigation.
- **DO NOT** leave backend endpoints unconsumed. If the API has `/users`, create the user management UI.
- **DO NOT** hardcode localhost URLs. Always use `apiRequest('/api/...')` from `@/api/client`.
- **DO NOT** use default browser alerts or prompts; use interactive stateful UI feedback (banners, modals, status toasts).
