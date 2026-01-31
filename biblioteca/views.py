from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.conf import settings
from django.utils import timezone
from .models import Libro, Prestamo, Multa
from datetime import datetime, timedelta
from django.http import JsonResponse
from .mongo_utils import get_mongo_db
from bson import ObjectId
import json

from django.contrib.auth.models import User
from pymongo import MongoClient

# Obtener conexión a MongoDB
db = get_mongo_db()

# Función helper para registrar logs en MongoDB (opcional)
def log_to_mongodb(collection_name, log_data):
    """
    Intenta registrar un log en MongoDB.
    Si falla, continúa silenciosamente sin interrumpir la aplicación.
    """
    try:
        db[collection_name].insert_one(log_data)
    except Exception:
        pass  # Ignorar errores de MongoDB


# ========================================
# VISTA: Página de Inicio
# ========================================
def inicio(request):
    """
    Página principal del sistema con resumen de estadísticas.
    Combina datos de MySQL (libros) y MongoDB (vistas/préstamos).
    """
    # Estadísticas de MySQL
    total_libros_mysql = Libro.objects.filter(activo=True).count()
    libros_disponibles = Libro.objects.filter(activo=True, stock__gt=0).count()
    
    # Estadísticas de MongoDB
    total_libros_mongo = 0
    top_libros = []
    mongodb_conectado = False
    
    try:
        from pymongo import MongoClient
        client = MongoClient(settings.MONGODB_CONNECTION_STRING)
        db_stats = client['biblioteca_estadisticas']
        
        # Contar documentos en MongoDB
        total_libros_mongo = db_stats.estadisticas.count_documents({})
        
        # Top 5 libros más vistos
        top_libros = list(db_stats.estadisticas.find().sort('views', -1).limit(5))
        
        mongodb_conectado = True
        client.close()
    except:
        pass
    
    context = {
        'total_libros_mysql': total_libros_mysql,
        'libros_disponibles': libros_disponibles,
        'total_libros_mongo': total_libros_mongo,
        'top_libros': top_libros,
        'mongodb_conectado': mongodb_conectado
    }

    return render(request, 'biblioteca/inicio.html', context)


# ========================================
# VISTA: Listar Libros
# ========================================
def listar_libros(request):
    """
    Lista todos los libros desde MySQL con búsqueda opcional.
    """
    # Buscar parámetro de búsqueda
    query = request.GET.get('q', '')
    
    if query:
        # Búsqueda en MySQL
        libros = Libro.objects.filter(
            titulo__icontains=query
        ) | Libro.objects.filter(
            autor__icontains=query
        )
    else:
        # Obtener todos los libros
        libros = Libro.objects.all()
    
    context = {
        'libros': libros,
        'query': query,
        'total_libros': libros.count()
    }
    
    return render(request, 'biblioteca/listar_libros.html', context)


# ========================================
# VISTA: Detalle de Libro
# ========================================
def detalle_libro(request, libro_id):
    """
    Muestra detalle de un libro desde MySQL.
    Registra la vista en MongoDB.
    """
    # Obtener libro desde MySQL
    libro = get_object_or_404(Libro, id=libro_id)
    
    # Obtener préstamos activos de este libro desde MySQL
    prestamos_activos = Prestamo.objects.filter(
        libro=libro,
        estado='ACTIVO'
    ).select_related('usuario')
    
    # Obtener estadísticas de MongoDB
    views = 0
    prestamos = 0
    
    try:
        client = settings.MONGO_CLIENT
        db_stats = client['biblioteca_estadisticas']
        
        # Buscar estadísticas del libro
        stats = db_stats.estadisticas.find_one({'libro_id': libro_id})
        
        if stats:
            views = stats.get('views', 0)
            prestamos = stats.get('prestamos', 0)
        
        # Incrementar vistas en MongoDB
        db_stats.estadisticas.update_one(
            {'libro_id': libro_id},
            {
                '$inc': {'views': 1},
                '$set': {
                    'titulo': libro.titulo,
                    'autor': libro.autor,
                    'ultima_vista': datetime.now()
                }
            },
            upsert=True
        )
        
        views += 1  # Actualizar contador local
        
    except Exception as e:
        # Si falla MongoDB, continuar sin estadísticas
        pass
    
    # Registrar en logs
    log_to_mongodb('logs', {
        'accion': 'ver_detalle',
        'libro_id': libro_id,
        'libro_titulo': libro.titulo,
        'timestamp': datetime.now()
    })
    
    context = {
        'libro': libro,
        'prestamos_activos': prestamos_activos,
        'disponible': libro.disponible,
        'views': views,
        'prestamos': prestamos
    }
    
    return render(request, 'biblioteca/detalle_libro.html', context)
  
# ========================================
# VISTA: Crear Libro
# ========================================
def crear_libro(request):
    """
    Formulario para agregar un nuevo libro.
    Guarda en MySQL y registra en MongoDB.
    """
    if request.method == 'POST':
        # Obtener datos del formulario
        titulo = request.POST.get('titulo')
        autor = request.POST.get('autor')
        isbn = request.POST.get('isbn')
        fecha_publicacion = request.POST.get('fecha_publicacion')
        precio = request.POST.get('precio')
        stock = request.POST.get('stock', 0)
        descripcion = request.POST.get('descripcion', '')

        try:
            # Verificar si el ISBN ya existe
            if Libro.objects.filter(isbn=isbn).exists():
                messages.error(request, f'❌ Ya existe un libro con el ISBN "{isbn}". Por favor usa un ISBN diferente.')
                return render(request, 'biblioteca/crear_libro.html', {
                    'titulo': titulo,
                    'autor': autor,
                    'isbn': isbn,
                    'fecha_publicacion': fecha_publicacion,
                    'precio': precio,
                    'stock': stock,
                    'descripcion': descripcion
                })

            # Guardar en MySQL usando Django ORM
            libro = Libro.objects.create(
                titulo=titulo,
                autor=autor,
                isbn=isbn,
                fecha_publicacion=fecha_publicacion,
                precio=precio,
                stock=stock,
                descripcion=descripcion
            )

            # Registrar en MongoDB (opcional)
            try:
                client = settings.MONGO_CLIENT
                
                # Crear documento en catálogo
                db_catalogo = client['biblioteca_catalogo']
                db_catalogo.libros.insert_one({
                    'libro_id': libro.id,
                    'titulo': titulo,
                    'autor': autor,
                    'isbn': isbn,
                    'fecha_creacion': datetime.now()
                })
                
                # Crear estadísticas iniciales
                db_stats = client['biblioteca_estadisticas']
                db_stats.estadisticas.insert_one({
                    'libro_id': libro.id,
                    'titulo': titulo,
                    'autor': autor,
                    'views': 0,
                    'prestamos': 0,
                    'calificacion_promedio': 0.0,
                    'fecha_creacion': datetime.now()
                })
            except:
                pass
            
            # Registrar en logs
            log_to_mongodb('logs', {
                'accion': 'crear_libro',
                'libro_id': libro.id,
                'libro_titulo': titulo,
                'isbn': isbn,
                'timestamp': datetime.now()
            })

            messages.success(request, f'✅ Libro "{titulo}" creado exitosamente con ISBN {isbn}')
            return redirect('listar_libros')

        except Exception as e:
            # Capturar error específico de ISBN duplicado
            if '1062' in str(e) or 'Duplicate entry' in str(e):
                messages.error(request, f'❌ El ISBN "{isbn}" ya está registrado. Usa un ISBN único.')
            else:
                messages.error(request, f'Error al crear libro: {str(e)}')

    return render(request, 'biblioteca/crear_libro.html')


# ========================================
# VISTA: Editar Libro
# ========================================
def editar_libro(request, libro_id):
    """
    Formulario para modificar un libro existente.
    Actualiza MySQL y sincroniza con MongoDB.
    """
    libro = get_object_or_404(Libro, id=libro_id)

    if request.method == 'POST':
        nuevo_isbn = request.POST.get('isbn')

        try:
            # Verificar si el nuevo ISBN ya existe en otro libro
            if nuevo_isbn != libro.isbn:
                if Libro.objects.filter(isbn=nuevo_isbn).exclude(id=libro_id).exists():
                    messages.error(request, f'❌ Ya existe otro libro con el ISBN "{nuevo_isbn}".')
                    return render(request, 'biblioteca/editar_libro.html', {'libro': libro})

            # Actualizar campos
            libro.titulo = request.POST.get('titulo')
            libro.autor = request.POST.get('autor')
            libro.isbn = nuevo_isbn
            libro.fecha_publicacion = request.POST.get('fecha_publicacion')
            libro.precio = request.POST.get('precio')
            libro.stock = request.POST.get('stock', 0)
            libro.descripcion = request.POST.get('descripcion', '')

            # Guardar en MySQL
            libro.save()

            # Sincronizar con MongoDB (opcional)
            try:
                client = settings.MONGO_CLIENT
                db_stats = client['biblioteca_estadisticas']
                
                db_stats.estadisticas.update_one(
                    {'libro_id': libro_id},
                    {
                        '$set': {
                            'titulo': libro.titulo,
                            'autor': libro.autor,
                            'ultima_actualizacion': datetime.now()
                        }
                    }
                )
            except:
                pass
            
            # Registrar en logs
            log_to_mongodb('logs', {
                'accion': 'editar_libro',
                'libro_id': libro_id,
                'libro_titulo': libro.titulo,
                'isbn': libro.isbn,
                'timestamp': datetime.now()
            })

            messages.success(request, f'✅ Libro "{libro.titulo}" actualizado exitosamente')
            return redirect('detalle_libro', libro_id=libro_id)

        except Exception as e:
            if '1062' in str(e) or 'Duplicate entry' in str(e):
                messages.error(request, f'❌ El ISBN "{nuevo_isbn}" ya está registrado en otro libro.')
            else:
                messages.error(request, f'Error al actualizar: {str(e)}')

    context = {'libro': libro}
    return render(request, 'biblioteca/editar_libro.html', context)


# ========================================
# VISTA: Eliminar Libro
# ========================================
def eliminar_libro(request, libro_id):
    """
    Elimina un libro del sistema MySQL.
    Archiva en MongoDB para auditoría.
    """
    libro = get_object_or_404(Libro, id=libro_id)

    if request.method == 'POST':
        titulo = libro.titulo

        try:
            # Archivar en MongoDB antes de eliminar
            try:
                client = settings.MONGO_CLIENT
                db_logs = client['biblioteca_logs']
                
                db_logs.libros_eliminados.insert_one({
                    'libro_id': libro_id,
                    'titulo': titulo,
                    'autor': libro.autor,
                    'isbn': libro.isbn,
                    'fecha_eliminacion': datetime.now(),
                    'motivo': request.POST.get('motivo', 'No especificado')
                })
            except:
                pass
            
            # Eliminar de MySQL
            libro.delete()

            # Registrar en logs
            log_to_mongodb('logs', {
                'accion': 'eliminar_libro',
                'libro_id': libro_id,
                'libro_titulo': titulo,
                'timestamp': datetime.now()
            })

            messages.success(request, f'Libro "{titulo}" eliminado correctamente')
            return redirect('listar_libros')

        except Exception as e:
            messages.error(request, f'Error al eliminar: {str(e)}')

    context = {'libro': libro}
    return render(request, 'biblioteca/confirmar_eliminacion.html', context)
  
# ========================================
# VISTA: Estadísticas
# ========================================
def estadisticas(request):
    """
    Dashboard con métricas y gráficas desde MySQL y MongoDB.
    """
    # Estadísticas de MySQL
    from django.db.models import Sum
    total_libros = Libro.objects.count()
    total_stock = Libro.objects.aggregate(Sum('stock'))['stock__sum'] or 0
    libros_activos = Libro.objects.filter(activo=True).count()
    libros_disponibles = Libro.objects.filter(activo=True, stock__gt=0).count()

    # Estadísticas de MongoDB
    total_views = 0
    top_vistos = []
    top_prestados = []

    try:
        from pymongo import MongoClient
        client = MongoClient(settings.MONGODB_CONNECTION_STRING)
        db_stats = client['biblioteca_estadisticas']

        # Total de vistas (suma de todos los views)
        pipeline = [
            {'$group': {'_id': None, 'total_views': {'$sum': '$views'}}}
        ]
        result = list(db_stats.estadisticas.aggregate(pipeline))
        total_views = result[0]['total_views'] if result else 0

        # Top 10 más vistos
        top_vistos = list(db_stats.estadisticas.find().sort('views', -1).limit(10))

        # Top 10 más prestados
        top_prestados = list(db_stats.estadisticas.find().sort('prestamos', -1).limit(10))

        client.close()
    except Exception as e:
        # Si falla MongoDB, continuar con valores vacíos
        pass

    # Actividad reciente (últimos 20 logs de MongoDB)
    try:
        logs_recientes = list(db.logs.find().sort('timestamp', -1).limit(20))
    except:
        logs_recientes = []

    # Registrar acceso al dashboard
    log_to_mongodb('logs', {
        'accion': 'ver_estadisticas',
        'timestamp': datetime.now()
    })

    context = {
        'total_libros': total_libros,
        'total_stock': total_stock,
        'libros_activos': libros_activos,
        'libros_disponibles': libros_disponibles,
        'total_views': total_views,
        'top_vistos': top_vistos,
        'top_prestados': top_prestados,
        'logs_recientes': logs_recientes
    }

    return render(request, 'biblioteca/estadisticas.html', context)


# ========================================
# VISTA: Dashboard
# ========================================
def dashboard(request):
    """
    Panel de control con métricas del sistema.
    Combina datos de MySQL y MongoDB.
    """
    # Estadísticas de MySQL
    total_prestamos_activos = Prestamo.objects.filter(estado='ACTIVO').count()
    total_prestamos_historico = Prestamo.objects.count()
    total_libros = Libro.objects.count()
    libros_disponibles = Libro.objects.filter(activo=True, stock__gt=0).count()
    
    # Estadísticas de MongoDB
    mongodb_stats = {
        'logs_count': 0,
        'libros_count': 0,
        'estadisticas_count': 0,
        'usuarios_count': 0,
        'total_documentos': 0,
        'mongodb_conectado': False
    }
    
    try:
        # Contar documentos en cada colección de MongoDB
        mongodb_stats['logs_count'] = db.logs.count_documents({})
        
        # Contar en otras bases de datos
        client = settings.MONGO_CLIENT
        mongodb_stats['libros_count'] = client['biblioteca_catalogo'].libros.count_documents({})
        mongodb_stats['estadisticas_count'] = client['biblioteca_estadisticas'].estadisticas.count_documents({})
        mongodb_stats['usuarios_count'] = client['biblioteca_usuarios'].usuarios.count_documents({})
        
        # Total de documentos en MongoDB
        mongodb_stats['total_documentos'] = (
            mongodb_stats['logs_count'] + 
            mongodb_stats['libros_count'] + 
            mongodb_stats['estadisticas_count'] + 
            mongodb_stats['usuarios_count']
        )
        mongodb_stats['mongodb_conectado'] = True
        
    except Exception as e:
        # Si MongoDB no está disponible, mantener valores en 0
        mongodb_stats['mongodb_conectado'] = False
    
    # Registrar acceso al dashboard
    log_to_mongodb('logs', {
        'accion': 'acceso_dashboard',
        'timestamp': datetime.now(),
        'ip': request.META.get('REMOTE_ADDR', 'unknown')
    })
    
    context = {
        'total_prestamos_activos': total_prestamos_activos,
        'total_prestamos_historico': total_prestamos_historico,
        'total_libros': total_libros,
        'libros_disponibles': libros_disponibles,
        'mongodb_stats': mongodb_stats,
    }
    
    return render(request, 'biblioteca/dashboard.html', context)


# ========================================
# VISTAS ADICIONALES: Préstamos
# ========================================

@login_required
def prestar_libro(request, libro_id):
    """
    Crea un préstamo en MySQL.
    """
    if request.method == 'POST':
        libro = get_object_or_404(Libro, id=libro_id)
        
        if libro.stock <= 0 or not libro.activo:
            messages.error(request, f"El libro '{libro.titulo}' no tiene stock disponible")
            return redirect('detalle_libro', libro_id=libro_id)
        
        prestamo_existente = Prestamo.objects.filter(
            libro=libro,
            usuario=request.user,
            estado='ACTIVO'
        ).exists()
        
        if prestamo_existente:
            messages.warning(request, "Ya tienes un préstamo activo de este libro")
            return redirect('detalle_libro', libro_id=libro_id)
        
        try:
            prestamo = Prestamo.objects.create(
                libro=libro,
                usuario=request.user,
                dias_prestamo=14
            )
            
            libro.stock -= 1
            libro.save()
            
            # Registrar en MongoDB
            try:
                client = settings.MONGO_CLIENT
                db_stats = client['biblioteca_estadisticas']
                
                db_stats.estadisticas.update_one(
                    {'libro_id': libro_id},
                    {'$inc': {'prestamos': 1}},
                    upsert=True
                )
            except:
                pass
            
            log_to_mongodb('logs', {
                "timestamp": datetime.now(),
                "usuario": request.user.username,
                "accion": "PRESTAMO_CREADO",
                "libro_id": libro.id,
                "prestamo_id": prestamo.id,
                "detalles": f"Préstamo del libro '{libro.titulo}'"
            })
            
            messages.success(
                request, 
                f"✅ Préstamo registrado exitosamente. Fecha de devolución: "
                f"{(timezone.now() + timedelta(days=14)).strftime('%d/%m/%Y')}"
            )
            
            return redirect('mis_prestamos')
            
        except Exception as e:
            messages.error(request, f"Error al crear préstamo: {str(e)}")
            return redirect('detalle_libro', libro_id=libro_id)
    
    return redirect('detalle_libro', libro_id=libro_id)


@login_required
def devolver_libro(request, prestamo_id):
    """
    Marca préstamo como devuelto en MySQL.
    """
    prestamo = get_object_or_404(Prestamo, id=prestamo_id, usuario=request.user)
    
    if prestamo.estado != 'ACTIVO':
        messages.warning(request, "Este préstamo ya fue devuelto")
        return redirect('mis_prestamos')
    
    try:
        prestamo.estado = 'DEVUELTO'
        prestamo.fecha_devolucion = timezone.now()
        prestamo.save()
        
        libro = prestamo.libro
        libro.stock += 1
        libro.save()
        
        log_to_mongodb('logs', {
            "timestamp": datetime.now(),
            "usuario": request.user.username,
            "accion": "DEVOLUCION",
            "libro_id": prestamo.libro.id,
            "prestamo_id": prestamo.id
        })
        
        messages.success(request, "✅ Libro devuelto exitosamente")
        
    except Exception as e:
        messages.error(request, f"Error al devolver libro: {str(e)}")
    
    return redirect('mis_prestamos')


@login_required
def mis_prestamos(request):
    """
    Lista préstamos del usuario desde MySQL.
    """
    prestamos = Prestamo.objects.filter(
        usuario=request.user
    ).select_related('libro').order_by('-fecha_prestamo')
    
    context = {
        'prestamos': prestamos,
        'total_prestamos': prestamos.count()
    }
    
    return render(request, 'biblioteca/mis_prestamos.html', context)

def crear_prestamo(request):
    """
    Vista avanzada para crear préstamos replicando el panel de admin.
    Permite definir fechas exactas, estados y días manualmente.
    """
    usuarios = User.objects.filter(is_active=True)
    # Traemos todos los libros activos, incluso si stock es 0, por si el admin quiere forzarlo
    # (Aunque idealmente validamos stock, en el admin de django te deja elegir cualquiera)
    libros = Libro.objects.filter(activo=True)

    if request.method == 'POST':
        # 1. Obtener datos del formulario
        usuario_id = request.POST.get('usuario')
        libro_id = request.POST.get('libro')
        
        # Datos específicos del admin panel
        fecha_dev_date = request.POST.get('fecha_devolucion_date') # input type="date"
        fecha_dev_time = request.POST.get('fecha_devolucion_time') # input type="time"
        estado = request.POST.get('estado')
        dias_prestamo = request.POST.get('dias_prestamo', 14)

        try:
            usuario = User.objects.get(id=usuario_id)
            libro = Libro.objects.get(id=libro_id)

            # 2. Procesar Fecha de Devolución (Combinar Fecha + Hora)
            fecha_devolucion_final = None
            if fecha_dev_date and fecha_dev_time:
                fecha_str = f"{fecha_dev_date} {fecha_dev_time}"
                # Convertimos string a objeto datetime
                fecha_naive = datetime.strptime(fecha_str, "%Y-%m-%d %H:%M")
                # Lo hacemos "aware" (con zona horaria) para que Django no se queje
                fecha_devolucion_final = timezone.make_aware(fecha_naive)

            # 3. Validar Stock (Opcional: Si quieres permitir forzar préstamos sin stock como el admin, quita este if)
            if libro.stock <= 0 and estado == 'ACTIVO':
                messages.warning(request, f"⚠️ El libro '{libro.titulo}' no tiene stock, pero se registrará el préstamo.")

            # 4. Crear el objeto en MySQL
            prestamo = Prestamo.objects.create(
                libro=libro,
                usuario=usuario,
                estado=estado,
                dias_prestamo=dias_prestamo,
                fecha_devolucion=fecha_devolucion_final
                # fecha_prestamo se pone auto_now_add=True en el modelo
            )

            # 5. Lógica de Negocio: Reducir Stock si es ACTIVO
            if estado == 'ACTIVO':
                libro.stock -= 1
                libro.save()

            # 6. Sincronización MongoDB (Solo contamos si es un préstamo nuevo real)
            try:
                client = MongoClient(settings.MONGODB_CONNECTION_STRING)
                db_stats = client['biblioteca_estadisticas']
                
                db_stats.estadisticas.update_one(
                    {'libro_id': int(libro.id)},
                    {
                        '$inc': {'prestamos': 1},
                        '$set': {
                            'titulo': libro.titulo,
                            'autor': libro.autor,
                            'ultima_actividad': datetime.now()
                        }
                    },
                    upsert=True
                )
                client.close()
            except Exception as e:
                print(f"Error Mongo: {e}")

            # 7. Log Auditoría
            log_to_mongodb('logs', {
                'accion': 'crear_prestamo_panel',
                'admin': request.user.username,
                'libro': libro.titulo,
                'estado_inicial': estado,
                'timestamp': datetime.now()
            })

            messages.success(request, f"✅ Préstamo creado correctamente (ID: {prestamo.id})")
            return redirect('listar_prestamos')

        except Exception as e:
            messages.error(request, f"Error al crear: {str(e)}")

    context = {
        'usuarios': usuarios,
        'libros': libros,
        'hoy': timezone.now().date(), # Para poner fecha default en el template
        'ahora': timezone.now().strftime('%H:%M') # Para poner hora default
    }
    return render(request, 'biblioteca/crear_prestamo.html', context)

def listar_prestamos(request):
    """
    Vista para listar todos los préstamos con filtros de estado.
    """
    # 1. Obtener parámetro de filtro (si existe)
    estado_filtro = request.GET.get('estado', '')
    query_busqueda = request.GET.get('q', '')

    # 2. Consulta base optimizada (trae datos de libro y usuario en la misma query)
    prestamos = Prestamo.objects.select_related('libro', 'usuario').all().order_by('-fecha_prestamo')

    # 3. Aplicar Filtros
    if estado_filtro in ['ACTIVO', 'DEVUELTO', 'VENCIDO']:
        prestamos = prestamos.filter(estado=estado_filtro)
    
    # Opcional: Búsqueda por usuario o libro
    if query_busqueda:
        prestamos = prestamos.filter(
            usuario__username__icontains=query_busqueda
        ) | prestamos.filter(
            libro__titulo__icontains=query_busqueda
        )

    # 4. Contexto
    context = {
        'prestamos': prestamos,
        'estado_actual': estado_filtro,
        'query_actual': query_busqueda
    }
    
    return render(request, 'biblioteca/listar_prestamos.html', context)

def registrar_devolucion(request, prestamo_id):
    """
    Vista Admin: Procesa la devolución de un libro.
    Cambia estado, fecha de devolución y recupera stock.
    """
    prestamo = get_object_or_404(Prestamo, id=prestamo_id)
    
    # 1. Validación: Si ya fue devuelto, no hacer nada
    if prestamo.estado == 'DEVUELTO':
        messages.warning(request, f"⚠️ El préstamo #{prestamo.id} ya fue devuelto anteriormente.")
        return redirect('listar_prestamos')
    
    try:
        # 2. Actualizar datos del Préstamo
        prestamo.estado = 'DEVUELTO'
        prestamo.fecha_devolucion = timezone.now()
        prestamo.save()
        
        # 3. Recuperar Stock del Libro
        libro = prestamo.libro
        libro.stock += 1
        libro.save()
        
        # 4. Auditoría en MongoDB
        log_to_mongodb('logs', {
            'accion': 'devolucion_admin',
            'admin': request.user.username,
            'usuario_prestamo': prestamo.usuario.username,
            'libro': libro.titulo,
            'fecha': datetime.now()
        })
        
        messages.success(request, f"✅ Libro '{libro.titulo}' devuelto correctamente. Stock recuperado.")
        
    except Exception as e:
        messages.error(request, f"Error al procesar devolución: {str(e)}")
        
    # Redirigir a la lista manteniendo los filtros si es posible, o limpia
    return redirect('listar_prestamos')