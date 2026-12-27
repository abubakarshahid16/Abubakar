/**
 * The page files rebuilt from the shared kit (standing rule R1). Each file listed here may use ONLY kit parts for a title, a button, a
 * status chip, a card, a table, a select, an input, a notice box and colour: kitOnly.test.ts fails the build when one styles its own.
 * A page joins this list the moment it is rebuilt; when all 11 are here the rule covers the whole app.
 */
export const KIT_PAGES: readonly string[] = [
  "components/kit/KitPreview.tsx",
  "components/dashboard/GlanceTiles.tsx",
  "components/dashboard/DashboardBrief.tsx",
  "views/TechnicalQueriesList.tsx",
  "views/TechnicalQueryDeadline.tsx",
  "views/ReviewCrsList.tsx",
  "components/review/workspace/landing/PaperPicker.tsx",
  "components/register/RegisterTable.tsx",
  "components/register/RegisterDesk.tsx",
  "components/register/TypeGroups.tsx",
  "components/register/RegisterDeskRecord.tsx",
  "components/register/RegisterRecord.tsx",
  "views/admin/ReplyApprovalModeSection.tsx",
  "views/TechnicalQueryBulkApproval.tsx",
  "views/TechnicalQueryApprovalStatus.tsx",
  "components/letters/LettersList.tsx",
  "components/letters/LettersTop.tsx",
  "components/letters/LetterDetail.tsx",
  "components/letters/LetterReply.tsx",
  "views/QuestionsAndLetters.tsx",
  "components/dashboard/ProjectViewCard.tsx",
  "views/ProjectView.tsx",
];
