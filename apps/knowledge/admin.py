from django.contrib import admin
from .models import Category, Tag, Folder, Document, DocumentChunk, KnowledgeLink, GeneratedContent


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ['name', 'color', 'created_at']


@admin.register(Tag)
class TagAdmin(admin.ModelAdmin):
    list_display = ['name', 'created_at']
    search_fields = ['name']


class DocumentChunkInline(admin.TabularInline):
    model = DocumentChunk
    extra = 0
    readonly_fields = ['chunk_index', 'token_count', 'es_id']


@admin.register(Folder)
class FolderAdmin(admin.ModelAdmin):
    list_display = ['name', 'parent', 'updated_at']
    search_fields = ['name']


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = ['title', 'folder', 'file_type', 'status', 'source', 'category', 'chunk_count', 'updated_at']
    list_filter = ['status', 'file_type', 'source', 'category']
    search_fields = ['title', 'raw_content', 'markdown_content']
    inlines = [DocumentChunkInline]


@admin.register(KnowledgeLink)
class KnowledgeLinkAdmin(admin.ModelAdmin):
    list_display = ['source', 'target', 'link_type', 'strength']


@admin.register(GeneratedContent)
class GeneratedContentAdmin(admin.ModelAdmin):
    list_display = ['title', 'gen_type', 'used_llm', 'created_at']
