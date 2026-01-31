from django.contrib import admin
from django.utils.html import format_html
from django.utils import timezone
from .models import Libro, Prestamo, Multa

# ========================================
# PERSONALIZACIÓN DEL PANEL
# ========================================
admin.site.site_header = "Administración Biblioteca UTH"
admin.site.site_title = "Portal Administrativo"
admin.site.index_title = "Gestión del Sistema Híbrido"

# ========================================
# ADMIN: LIBRO
# ========================================
@admin.register(Libro)
class LibroAdmin(admin.ModelAdmin):
    # Columnas visibles en la lista
    list_display = ('titulo', 'autor', 'isbn', 'stock_visual', 'precio_formateado', 'activo', 'fecha_publicacion')
    
    # Buscador (permite buscar por título, autor o ISBN)
    search_fields = ('titulo', 'autor', 'isbn')
    
    # Filtros laterales
    list_filter = ('activo', 'fecha_publicacion', 'fecha_creacion')
    
    # Edición rápida desde la lista
    list_editable = ('activo',)
    
    # Elementos por página
    list_per_page = 20
    
    # Organización del formulario al crear/editar
    fieldsets = (
        ('Información General', {
            'fields': ('titulo', 'autor', 'isbn', 'descripcion')
        }),
        ('Inventario y Finanzas', {
            'fields': ('stock', 'precio', 'activo')
        }),
        ('Detalles de Publicación', {
            'fields': ('fecha_publicacion',)
        }),
    )

    # Método para colorear el stock según cantidad
    def stock_visual(self, obj):
        if obj.stock == 0:
            color = 'red'
            texto = 'AGOTADO'
        elif obj.stock < 5:
            color = 'orange'
            texto = f'{obj.stock} (Bajo)'
        else:
            color = 'green'
            texto = str(obj.stock)
            
        return format_html(
            '<span style="color: {}; font-weight: bold;">{}</span>',
            color, texto
        )
    stock_visual.short_description = 'Stock'

    # Usar la propiedad del modelo para el precio
    def precio_formateado(self, obj):
        return obj.precio_formateado
    precio_formateado.short_description = 'Precio'


# ========================================
# ADMIN: PRÉSTAMO
# ========================================
@admin.register(Prestamo)
class PrestamoAdmin(admin.ModelAdmin):
    list_display = ('id', 'libro', 'usuario', 'fecha_prestamo', 'estado_visual', 'fecha_devolucion')
    list_filter = ('estado', 'fecha_prestamo', 'fecha_devolucion')
    search_fields = ('libro__titulo', 'usuario__username', 'usuario__email')
    
    # Autocompletar campos relacionados (útil si hay muchos libros/usuarios)
    autocomplete_fields = ['libro', 'usuario']

    # Acción personalizada para marcar devoluciones masivas
    actions = ['marcar_como_devuelto']

    def estado_visual(self, obj):
        colores = {
            'ACTIVO': 'blue',
            'DEVUELTO': 'green',
            'VENCIDO': 'red'
        }
        color = colores.get(obj.estado, 'black')
        return format_html(
            '<strong style="color: {};">{}</strong>',
            color, obj.get_estado_display()
        )
    estado_visual.short_description = 'Estado'

    def marcar_como_devuelto(self, request, queryset):
        # Actualizamos masivamente
        actualizados = queryset.update(
            estado='DEVUELTO',
            fecha_devolucion=timezone.now()
        )
        
        # Ojo: queryset.update no dispara el método save() del modelo, 
        # así que el stock no se actualizará automáticamente aquí.
        # Si necesitas actualizar el stock, deberías iterar sobre los objetos:
        # for prestamo in queryset: prestamo.save() ... pero es más lento.
        
        self.message_user(request, f"{actualizados} préstamos marcados como DEVUELTOS.")
    marcar_como_devuelto.short_description = "Marcar seleccionados como DEVUELTOS"


# ========================================
# ADMIN: MULTA
# ========================================
@admin.register(Multa)
class MultaAdmin(admin.ModelAdmin):
    list_display = ('id', 'info_prestamo', 'monto', 'estado_pago', 'fecha_creacion')
    list_filter = ('pagada', 'fecha_creacion')
    search_fields = ('prestamo__usuario__username', 'prestamo__libro__titulo')

    def info_prestamo(self, obj):
        return f"{obj.prestamo.usuario.username} - {obj.prestamo.libro.titulo}"
    info_prestamo.short_description = 'Usuario / Libro'

    def estado_pago(self, obj):
        if obj.pagada:
            return format_html('<span style="color: green;">✅ PAGADA</span>')
        return format_html('<span style="color: red;">❌ PENDIENTE</span>')
    estado_pago.short_description = 'Estado'