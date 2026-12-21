// Server page entry points for the Knowledge Base module. Client components
// import from ./components directly so this barrel never reaches the browser.
export { default as HelpArticlesIndexPage } from './pages/HelpArticlesIndexPage';
export { default as HelpArticleDetailPage, generateHelpArticleMetadata } from './pages/HelpArticleDetailPage';
export { default as ManageArticlesPage } from './pages/ManageArticlesPage';
export { default as ArticleEditorPage } from './pages/ArticleEditorPage';
export { default as UploadArticlePage } from './pages/UploadArticlePage';
