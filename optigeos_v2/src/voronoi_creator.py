# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
import matplotlib.pyplot as plt
import numpy as np
from shapely.geometry import GeometryCollection
import shapely.affinity as affinity
from shapely.geometry import GeometryCollection
import numpy as np
from shapely.geometry import Polygon, GeometryCollection
import shapely
import shapely.geometry as sg
from shapely.ops import unary_union
from shapely import contains_xy, get_coordinates, line_interpolate_point

import numpy as np
import matplotlib.pyplot as plt
from scipy.spatial import Voronoi, HalfspaceIntersection, ConvexHull
from shapely.geometry import Polygon, MultiPoint, Point
from shapely import voronoi_polygons

from shapely import voronoi_polygons, contains_xy
from shapely.geometry import Polygon, MultiPoint, Point, GeometryCollection
from shapely import intersection, get_parts, get_coordinates
from shapely.geometry.polygon import orient
from scipy.optimize import brentq, linprog


# class Voronoi_creator():

#     def vertices_to_Polygon(self, vertices: np.ndarray)->Polygon:
#         assert vertices.shape[1] == 2, "Vertices doesn't have the right shape"
#         return Polygon.from_tuples(vertices) 
    
#     @staticmethod
#     def _approximate_circle(c: Tuple, r_circle:float, N:int)->np.ndarray:
#         # c = (x_c, y_c) is the center of the circle
#         # r is the radius of the circle
#         # N is the number of vertices for the regular polygon
        
#         x_c, y_c = c  # Unpack the center coordinates
        
#         # Calculate the circumradius of the polygon (the radius of the circumscribed circle)
#         r_polygon = r_circle / np.cos(np.pi / N)
        
#         # Calculate the angles for each vertex of the polygon
#         angles = np.linspace(0, 2 * np.pi, N, endpoint=False)
        
#         # Calculate the coordinates of the vertices of the polygon
#         x_vertices = x_c + r_polygon * np.cos(angles)
#         y_vertices = y_c + r_polygon * np.sin(angles)
        
#         return np.hstack([x_vertices[:, None], y_vertices[:, None]])
    
#     def handle_tree(self, tree_center:np.ndarray, tree_distance: float, granularity:int = 5)->Polygon:
#         #Approximate circles by polygons of given vertex number, the more the slower the algorithm, finding the minimal decomposition
#         #tree_center = np.array([45., 45.])
#         #tree_distance = 6.
#         circle_approx = self._approximate_circle(tree_center, tree_distance, 5)
#         return Polygon.from_tuples(circle_approx)
    
#     @staticmethod
#     def centroid_region(vertices: np.ndarray):
#         #We use the well known formula to compute the centroid of a polygon with vertices "vertices": https://en.wikipedia.org/wiki/Centroid#Centroid_of_polygon
#         xi = vertices[:, 0]
#         xi1 = np.roll(vertices[:, 0], -1)

#         yi = vertices[:, 1]
#         yi1 = np.roll(vertices[:, 1], -1)
#         A = 0.5 * np.sum(xi * yi1 - xi1 * yi)
#         C_x = 1 / (6 * A) * np.sum((xi + xi1) * (xi * yi1 - xi1 * yi))
#         C_y = 1 / (6 * A) * np.sum((yi + yi1) * (xi * yi1 - xi1 * yi))
#         return np.array([C_x, C_y]), A

#     @staticmethod
#     def is_subset(polygon1, polygon2):
#         #is polygon 1 subset of polygon 2
#         return polygon2.covers(polygon1)

#     @staticmethod
#     def is_eps_subset(polygon1: sg.Polygon, polygon2: sg.Polygon, eps=100*sys.float_info.epsilon)->bool:
#         """Due to floating point errors, is_subset is sometimes not sufficient hence we need to buffer the polygon by some eps value"""
#         return Voronoi_creator.is_subset(polygon1, polygon2.buffer(eps))

#     @staticmethod
#     def mirror_point(p: np.ndarray, a:np.ndarray, b:np.ndarray)->np.ndarray:
#         "Vectorised way to mirror points p over the hyperplanes {x: ax = b}"
#         dot_product=np.einsum("id, jd->ij", a, p) #np.dot(a, p)
#         projection_factor=(dot_product - b[:, None])/(np.linalg.norm(a, axis=1)**2)[:, None]
#         return p[None]- 2 * np.einsum("ij, id->ijd", projection_factor, a)

#     @staticmethod
#     def filter_regions(vor):
#         #Filters out unbounded and empty regions
#         return [reg for reg in  vor.regions if (-1 not in reg) and len(reg)>0]

#     @staticmethod
#     def _convex_decompose_triangles(property_polygon: Polygon, holes: Optional[List[Polygon]] = None)->List[Polygon]:
#         if holes is None:
#             #This case could be done more efficiently
#             return Polygon.convex_decompose(property_polygon)
#         else:
#             #Do the decomposition into triangles, with holes
#             return Polygon.convex_decompose(property_polygon, holes = holes)
    
#     @staticmethod
#     def _convert_to_shapely_polygon(py2d_polygon : Polygon):
#         "Convert py2d Polygon to shapely Polygon"
#         return sg.Polygon(np.stack([ np.array([p.x, p.y]) for p in py2d_polygon.points]))
    
#     @staticmethod
#     def _is_convex(poly : sg.Polygon):
#         #use this: https://www.geeksforgeeks.org/check-if-given-polygon-is-a-convex-polygon-or-not/
#         return poly.equals(poly.convex_hull)
    
#     def get_convex_mergable_polygon_tuples(self, polygon_list: List[sg.Polygon])->List[Tuple[int]]:
#         "Given a list of shapely Polygons, check which combination of each of them is convex"
#         N = len(polygon_list)

#         # Create the set {0, 1, ..., N-1}
#         set_n = range(N)
#         mergeable = []
#         for r in range(1, N + 1):  # r goes from 2 to n (the length of the subset)
#             combi = list(itertools.combinations(set_n, r))
#             mergeable += [c for c in combi if self._is_convex(unary_union([polygon_list[i] for i in c]))]
#         return mergeable

#     @staticmethod
#     def minimal_decomposition_helper(X: np.ndarray, solver_name='gurobi'):
#         """To find a minimal decomposition, we solve a Binary problem. x_ij is 1 if polygon 1 is in mergable, 0 else.
#         y_j is 1 if mergable[j] should be taken.

#         Min_y sum_j y_j st. sum x_ij y_j = 1 for all j

#         In many cases X is TU (totally unimodular), then we can set y to be continuous.
#         """
#         # Dimensions of the matrix X
#         m = len(X)  # number of rows
#         n = len(X[0])  # number of columns

#         # Create a new model
#         try:
#             model = Model(sense='MIN', solver_name = solver_name) #, solver_name='CBC'
#         except:
#             model = Model(sense='MIN', solver_name = 'CBC')
#         y = [model.add_var(var_type=CONTINUOUS) for j in range(n)]
#         #TODO I believe X is always TU, proof? Takes a lot of time to check
#         # is_TU = is_totally_unimodular(X)
#         # if is_TU:
#         #     # Define the continuous decision variables y_j for each column j, in case X is TU
#         #     y = [model.add_var(var_type=CONTINUOUS) for j in range(n)]
#         # else:# Define the binary decision variables y_j for each column j
#         #     y = [model.add_var(var_type=BINARY) for j in range(n)]

#         # Add the constraints: sum_j x_{i,j} * y_j = 1 for all rows i
#         for i in range(m):
#             model += xsum(X[i][j] * y[j] for j in range(n)) == 1

#         # Set the objective: minimize the sum of y_j
#         model.objective = xsum(y[j] for j in range(n))

#         # Optimize the model
#         model.optimize()

#         # Output the results
#         if model.status._value_ == 0:
#             assert np.all([np.isclose(y_value.x, 0) or np.isclose(y_value.x, 1) for y_value in y]), "X was not totally unimodular. So try again with binary formulation"
#             return y
#         else:
#             print("No optimal solution found.")

#     def _get_minimal_decomposition_from_polygon_list(self, polygon_list: List[sg.Polygon])->List[sg.Polygon]:
#         #finding minimal decomposition is NP-hard by p.369 in https://link.springer.com/content/pdf/10.1007/BFb0012751.pdf
#         N = len(polygon_list)
#         mergeable = self.get_convex_mergable_polygon_tuples(polygon_list)
#         X = np.vstack([np.array([i in c for c in mergeable], dtype = np.int16) for i in range(N)]) # X_ij = 1 if polygon_i in sigma_j, where sigma_j is the tuple in mergable
        
#         y = self.minimal_decomposition_helper(X)

#         to_merge = [c for i, c in enumerate(mergeable) if y[i].x > 0.5]
#         return [unary_union([polygon_list[i] for i in c]) for c in to_merge]
    
#     def get_minimal_decomposition(self, property_Polygon: Polygon, *holes):
#         if len(holes) == 0:
#             triangle_decomposed_property_ls: List[Polygon] = self._convex_decompose_triangles(property_Polygon)
#         else:
#             triangle_decomposed_property_ls: List[Polygon] = self._convex_decompose_triangles(property_Polygon, list(holes))
#         traingle_sg_polygon_ls: List[sg. Polygon] = [self._convert_to_shapely_polygon(convex_poly) for convex_poly in triangle_decomposed_property_ls] 
#         return self._get_minimal_decomposition_from_polygon_list(traingle_sg_polygon_ls)	 #List[sg.Polygon]
    
#     @staticmethod
#     def _distribute_NBHE_to_M_clusters(N : int, M :int , r_values: List[float]):
#         """Distribute the number of BHEs to the clusters depending on their area

#         Args:
#             N (int): Number of BHEs
#             M (int): Number of clusters
#             r_values (List[float], length M): Ratios of the area

#         Returns:
#             List[int]: Returns the distribution of the points, with minimal average difference
#         """
#         try: 
#             model = Model(solver_name="GRB")
#         except InterfacingError:
#             print("Problem with Gurobi license, utilizing free version. Might be slower!")
#             model = Model(solver_name="CBC")

#         # Decision variables: lambda_i (integer) and z_i (continuous)
#         lambda_vars = [model.add_var(var_type='I', name=f"lambda_{i}") for i in range(M)]  # integer variables
#         z_vars = [model.add_var(lb=1, ub=r_values[i], var_type='C', name=f"z_{i}") for i in range(M)]  # continuous variables

#         # Objective: minimize sum of z_i
#         model.objective = xsum(z_vars)

#         # Constraints
#         for i in range(M):
#             model += r_values[i] - lambda_vars[i] <= z_vars[i] 
            
#             model += -(r_values[i] - lambda_vars[i]) <= z_vars[i] 

#             model += lambda_vars[i] >= 1

#         # sum_i^M lambda_i = N (sum of lambda's should equal N)
#         model += xsum(lambda_vars) == N

#         # Solve the model
#         model.optimize()
#         if model.status.value == 0:
#             print("Optimal Solution Found:")
#             for i in range(M):
#                 print(f"lambda_{i}: {lambda_vars[i].x}, z_{i}: {z_vars[i].x}")
#             print(f"Objective value (sum of z_i): {model.objective_value}")
#             return [int(lambda_vars[i].x) for i in range(M)]
#         else:
#             raise RuntimeError("No optimal solution found.")

    
#     def _get_number_per_cluster(self, n_points: int, polygon_list: List[sg.Polygon]):
#         N = len(polygon_list) #number of clusters
#         whole_area = unary_union(polygon_list).area
#         area_ratio = np.array([polygon.area / whole_area for polygon in polygon_list])
#         return  self._distribute_NBHE_to_M_clusters(n_points, N, n_points * area_ratio)#np.ceil(np.array(area_ratio) * n_points)

#     @staticmethod
#     def generate_points(polygon: sg.Polygon, N: int, d_min:float, strict = True):
#         #Generate N points in a polygon given by its extreme points, with a minimal distance d_min.
#         #This is just a simple methods to produce feasible px, py.
#         valid_points = []

        
#         while len(valid_points) < N:
#             # Generate a random point within the bounding box of the polygon
#             min_x, min_y, max_x, max_y = polygon.bounds
#             candidate = sg.Point(np.random.uniform(min_x, max_x), np.random.uniform(min_y, max_y))
            
#             # Check if the candidate is within the polygon
#             if polygon.contains(candidate):
#                     # Check for minimum distance from existing valid points
#                     if (not strict) or all(candidate.distance(sg.Point(p)) >= d_min for p in valid_points):
#                         valid_points.append(candidate)

#         return valid_points

#     @staticmethod
#     def from_vertices_to_constraints(vertices: np.ndarray, show: bool=True)->list[tuple]: 
#         """Generate vectors a_i, b_i for inequality constraints <a_i,x><=b, form the vertices of a convex polygon

#         Args:
#             vertices (np.ndarray): Vertices of the convex polygon of shape Nx2, in clockwise order!!! #FIXME change this later if necessary
#             show (bool, optional): Wether to show a plot of the situation. Defaults to True.

#         Returns:
#             list[tuple]: format ([...], .)=(a_i, b_i)
#         """
#         # Initialize lists to store coefficients
#         coefficients = []

#         # Iterate over each polygon
#         #for polygon in polygons.geometry:
#         # Extract vertices of the polygon

#         # Calculate coefficients for each edge
#         for i in range(len(vertices) - 1):
#             x1, y1 = vertices[i]
#             x2, y2 = vertices[i + 1]

#             # Calculate edge vector
#             edge_vector = [y1 - y2, x2 - x1]

#             # Calculate coefficients
#             a = edge_vector
#             b = np.dot(edge_vector, [x1, y1])

#             # Append coefficients to the list
#             coefficients.append((a, b))

#         # Print the coefficients
#         #print("The coefficients: <a_i, x><=b_i are given by:")
#         #for idx, (a, b) in enumerate(coefficients):
#         #    print(f"a_{idx}: {a}, b_{idx}: {b}")
#         if show: 
#             # Print the coefficients
#             print("The coefficients: <a_i, x><=b_i are given by:")
#             for idx, (a, b) in enumerate(coefficients):
#                 print(f"a_{idx}: {a}, b_{idx}: {b}")
#             # Plot the polygon
#             plt.figure(figsize=(6, 6))
#             plt.plot(vertices[:, 0], vertices[:, 1], '-o', color='blue')
#             for i_ in range(len(vertices)-1):
#                 x_start, y_start = 1/2*(vertices[i_]+vertices[i_+1])
#                 dx, dy = coefficients[i_][0]
#                 length=np.linalg.norm(coefficients[i_][0])
#                     # Plotting the arrow
#                 plt.arrow(x_start, y_start, dx, dy,length_includes_head=True,
#                             head_width=0.1*length, head_length=0.1*length, fc='green', ec='green')
#             plt.xlabel('X')
#             plt.ylabel('Y')
#             plt.title('Polygon Plot')
#             plt.grid(True)
#             plt.gca().set_aspect('equal', adjustable='box')
#             plt.show()
#         return coefficients

#     def voronoi_polygon(self, init_points: np.ndarray, polygon: sg.Polygon, max_attempt: int = 10):
#         "Given initial points and a polygon compute the centroids of the Voronois tessalation using a mirroring of the polygon."
#         N = init_points.shape[0]
#         vertices=np.array(polygon.exterior.coords)
#         coefficients=Voronoi_creator.from_vertices_to_constraints(vertices, show=False)
#         A, b=zip(*coefficients)
#         A=np.array(A)
#         b=np.array(b)
#         #points=init_points.copy()

#         p_mirror = self.mirror_point(init_points, A, b)
#         p_mirror_long=p_mirror.reshape(A.shape[0]*init_points.shape[0], 2)
#         within_mask=np.apply_along_axis(lambda x: polygon.contains(sg.Point(x)), axis=1, arr=p_mirror_long)
#         p_mirror_long=p_mirror_long[~ within_mask]
#         points=np.vstack([init_points, p_mirror_long])
#         vor = sp.spatial.Voronoi(points)
#         bounded_regions=self.filter_regions(vor)  #filter out regions, that are unbounded or empty
#         #corners = [(bounding_box[0], bounding_box[2]), (bounding_box[1], bounding_box[2]), (bounding_box[1], bounding_box[3]), (bounding_box[0], bounding_box[3])]
#         #bbox_polygon = sg.Polygon(corners)
#         eps = 1000 * sys.float_info.epsilon
#         #We need this because polygon.covers(polygon) doesn't always returns true even if it would be, so we utilize a very small buffer zone around the bigger polygon
#         for _ in range(max_attempt):
#             try: 
#                 vor.filtered_regions=[region for region in bounded_regions if self.is_eps_subset(sg.Polygon(vor.vertices[region]), polygon, eps = eps)]
#                 assert len(vor.filtered_regions) == N, "Number of clusters changed"
#             except Exception:
#                 print("Failed to find every subset of polygon increasing eps")
#                 eps *= 10
#         vor.filtered_points = init_points.copy()
#         return vor

#     def get_centroids(self, cluster_polygons: List[sg.Polygon], return_area: bool = True)->Union[List[np.ndarray], Tuple[List[np.ndarray], List[float]]]:
#         """For each cluster given as a shapely polygon, compute the centroids of that cluster. 

#         Args:
#             cluster_polygons (List[sg.Polygon]): List of Polygons
#             return_area (bool, optional): Whether to return the area of the polygon as well. Defaults to True.

#         Returns:
#             _type_: _description_
#         """
#         centroids = []
#         areas = []
#         for region in cluster_polygons:
#             #if type(region) == sg.multipolygon.MultiPolygon: 
#             #    region = region.convex_hull
#             x, y = region.exterior.xy
#             vertices=np.vstack([np.hstack([np.array(x)[:, None], np.array(y)[:, None]]), np.array([x[0], y[0]])])
#             centroid, area = self.centroid_region(vertices)
#             centroids.append(list(centroid))
#             areas.append(area)
#         if return_area:
#             return centroids, areas
#         else:
#             return centroids

#     def Lloyds_algorithm(self, init_points:np.ndarray, polygon:sg.Polygon, maxiter: int = 1000, return_voronoi : bool = False, show: bool = False, tol :float = 10e-5, **kwargs)->Union[np.ndarray, ss.Voronoi]:
#         """Given initial points and a polygon comput the centroids of the Voronois tessalation.

#         Args:
#             init_points (np.ndarray): Initial points, shoulw be of size [N, 2]
#             polygon (sg.Polygon): Polygon of the property to consider
#             maxiter (int, optional): Maximum number of iterations. Defaults to 1000.
#             return_voronoi (bool, optional): Wether to return the vor object. Defaults to False.
#             show (bool, optional): Wether to plot the current iteration. Defaults to False.
#             tol (float, optional): Tolerance for convergence. Defaults to 10e-5.

#         Returns:
#             Union[np.ndarray, ss.Voronoi]: Centroids of the tessalations, Voronois object
#         """
#         #The relaxation c.f. https://people.sc.fsu.edu/~jburkardt/vt2/miniconference_2010/xiao.pdf doesn't work with holes
#         c_it = init_points.copy()
#         #is_convex_bool = is_convex(polygon)
#         #if not is_convex_bool:
#         #    convex_hull_polygon = polygon.convex_hull
#         #else:
#         #    convex_hull_polygon = polygon #.copy()
#         buffer = kwargs.get("buffer")
#         for _it in range(maxiter):
#             #allows holes as well: https://link.springer.com/article/10.1007/s11750-008-0055-2
#             vor = self.voronoi_polygon(c_it, polygon)
#             #vor = voronoi_polygon(c_it, convex_hull_polygon)
#             # if not is_convex_bool:
#             #     vor.filtered_polygons = [sg.Polygon(vor.vertices[region]).intersection(polygon) for region in vor.filtered_regions]
#             # else:
#             #     vor.filtered_polygons = [sg.Polygon(vor.vertices[region]) for region in vor.filtered_regions]
#             vor.filtered_polygons = [sg.Polygon(vor.vertices[region]) for region in vor.filtered_regions]
#             if buffer is not None:
#                 vor.feasible_polygons = [sg.Polygon(vor.vertices[region]).buffer(buffer) for region in vor.filtered_regions]
#             else:
#                 vor.feasible_polygons = vor.filtered_polygons.copy()
#             centroids = np.array(self.get_centroids(vor.filtered_polygons, False))
#             #In order to connect the correct points to the correct cluster we solve an LP
#             cost_matrix = np.linalg.norm(centroids[:, np.newaxis] - c_it, axis=2)
#             _, col_indices = linear_sum_assignment(cost_matrix)
#             c_it_permuted = c_it[col_indices]
#             if np.max(np.linalg.norm(centroids - c_it_permuted, axis=1)) < tol:
#                 if show:
                    
#                     self.plot_lyold_iteration(vor.filtered_points, vor.filtered_polygons, buffer) #-3 if d_min = 6
#                     print(f"Lloyd's algorithm stopped after {_it} iterations")
#                 break

#             c_it=centroids.copy()
#         if return_voronoi:
#             return centroids, vor
#         else:
#             return centroids

#     def compute_voronois(self, n_points: int, polygon_list: List[sg.Polygon], d_min: float):
#         num_per_cluster = self._get_number_per_cluster(n_points, polygon_list)
#         voronois = []
#         for index , polygon in enumerate(polygon_list):
#             points=np.vstack([np.array([p.x, p.y])[None] for p in  Voronoi_creator.generate_points(polygon, num_per_cluster[index], d_min = d_min, strict= False)])

#             centroids, vor = self.Lloyds_algorithm(points,polygon, maxiter = 1000, return_voronoi=True, show = False, buffer = -d_min / 2)
#             voronois.append(vor)
#         return voronois
    
#     @staticmethod
#     def create_grid_within_polygon(polygon: sg.Polygon, grid_size:int=1., eps: float = 10e-5):
#         # Get the bounds of the polygon
#         minx, miny, maxx, maxy = polygon.bounds
        
#         # Create a grid of points within the bounding box
#         x_vals = np.arange(minx+eps, maxx +grid_size, grid_size) # we want to include the end if it is still in there, hence add grid_size
#         y_vals = np.arange(miny+eps, maxy+grid_size, grid_size)

#         X, Y = np.meshgrid(x_vals, y_vals)

#         Points = np.hstack([X.flatten()[:, None], Y.flatten()[:, None]])

#         mask = np.apply_along_axis(lambda x: polygon.contains(sg.Point(x)), 1,Points)
#         if np.all(~ mask): #none of the points is in the given polygon, but we want at least 1 point.
#             return np.hstack([np.atleast_2d(polygon.centroid.xy[0]), np.atleast_2d(polygon.centroid.xy[1])])
#         else:
#             return Points[mask]
        
#     def get_grid_for_polygon(self, polygon: sg.Polygon, grid_size, buffer :float = -3):
#             buffered_poly = polygon.buffer(buffer )
#             if buffered_poly.is_empty: #if polygon shrinks to None, then return the polygon centroid
#                 return np.hstack([np.atleast_2d(polygon.centroid.xy[0]), np.atleast_2d(polygon.centroid.xy[1])])
#             else:
#                 return self.create_grid_within_polygon(buffered_poly, grid_size) #else return a grid of that polygon


#     def plot_lyold_iteration(self, initial_points: np.ndarray, cluster_polygons: List[sg.Polygon], buffer_zone: float = - 3., ax = None)-> None:
#         #initial_points: vor.filtered_points
#         #cluster_polygons: vor.filtered_polygons
#         #buffer_zone = - d_min
#         return_ax = not ax is None
#         if not return_ax:
#             fig = plt.figure()
#             ax = fig.gca()
#         # Plot initial points
#         ax.plot(initial_points[:, 0], initial_points[:, 1], 'b.')

#         centroids = self.get_centroids(cluster_polygons, False)
#         # Plot ridges points
#         for i, region in enumerate(cluster_polygons):
#             x, y = region.exterior.xy
#             #plot and fill region exterior
#             ax.plot(x, y,'go')
#             ax.fill(x, y, alpha=0.1, color='red')
#             #plot centroids
#             ax.plot(centroids[i][0], centroids[i][1], 'r.')
#             #fill buffered area
#             bx, by=region.buffer(buffer_zone).exterior.xy
#             ax.fill(bx, by, alpha=0.3, color='green')
#         if not return_ax:
#             plt.show()
#         else:
#             return ax



from itertools import combinations
def is_totally_unimodular(matrix):
    "Checks if the matrix is totally unimodular."
    #TODO find a faster implementation
    # Convert the matrix to a numpy array
    matrix = np.array(matrix)
    
    # Get the number of rows and columns
    rows, cols = matrix.shape
    
    # Check all square submatrices
    for size in range(1, min(rows, cols) + 1):
        for row_indices in combinations(range(rows), size):
            for col_indices in combinations(range(cols), size):
                submatrix = matrix[np.array(row_indices)][:, np.array(col_indices)]
                det = int(np.linalg.det(np.atleast_2d(submatrix)))  # Compute determinant
                if det not in {0, 1, -1}:
                    return False  # If determinant is not 0, 1, or -1, return False
                
    return True  # All determinants are 0, 1, or -1

from shapely.ops import triangulate, unary_union
def decompose_to_convex(polygon):
    """
    Decomposes a concave polygon into a list of convex polygons.
    
    Strategy:
    1. Perform a Constrained Delaunay Triangulation.
    2. Filter triangles to keep only those inside the original polygon.
    3. Greedily merge adjacent polygons if the result remains convex.
    """
    
    # --- Step 1: Triangulate ---
    # shapely.ops.triangulate creates a Delaunay triangulation of the vertices.
    # This covers the convex hull, so we get triangles outside the polygon too.
    all_triangles = triangulate(polygon)
    
    # --- Step 2: Filter ---
    # Keep only triangles whose centroid is strictly inside the original polygon.
    # (using a small buffer for numerical stability on edges)
    parts = [t for t in all_triangles if polygon.contains(t.centroid)]
    
    # --- Step 3: Greedy Merge (Hertel-Mehlhorn Heuristic) ---
    # We iteratively attempt to merge a polygon with its neighbors.
    # If Union(A, B) is convex, we replace A and B with the Union.
    
    def is_convex(poly):
        # A polygon is convex if it is almost equal to its convex hull
        return poly.convex_hull.difference(poly).area < 1e-5

    merged_something = True
    
    while merged_something:
        merged_something = False
        new_parts = []
        
        while parts:
            current = parts.pop(0)
            did_merge = False
            
            # Check against all remaining parts
            for i, other in enumerate(parts):
                # Optimization: Only check if they touch (share an edge)
                if not current.touches(other):
                    continue
                
                # Attempt Union
                union_poly = unary_union([current, other])
                
                # Check Convexity
                # Note: union_poly might be a MultiPolygon if touch is just a vertex,
                # but 'touches' usually implies edge overlap in triangulation context.
                if union_poly.geom_type == 'Polygon' and is_convex(union_poly):
                    # Successful merge
                    parts.pop(i)       # Remove 'other' from list
                    parts.insert(0, union_poly) # Put merged result back to try more merges
                    did_merge = True
                    merged_something = True
                    break
            
            if not did_merge:
                new_parts.append(current)
        
        parts = new_parts
        
    return parts




def intersect_collection_with_polygon(collection, mask_poly):
    """
    Intersects every geometry in a collection with a mask polygon 
    while preserving the original sequence.
    """
    # 1. Extract the geometries into a numpy array (preserves order)
    geoms_array = get_parts(collection)
    
    # 2. Perform vectorized intersection
    # This broadcasts mask_poly across every element in geoms_array
    intersected_geoms = intersection(geoms_array, mask_poly)
    
    # 3. Re-wrap into a new GeometryCollection
    # .tolist() converts the numpy array back to a list of shapely objects
    return GeometryCollection(intersected_geoms.tolist())

def lloyd_algorithm(boundary: Polygon, n_points, iterations=100, tolerance=1e-3):
    """
    Computes Lloyd's algorithm to distribute n_points within a convex polygon.
    
    boundary: Polygon defining convex polygon.
    n_points: Number of boreholes/points.
    iterations: Max number of iterations.
    tolerance: Convergence threshold (mean shift of points).
    """
    min_x, min_y, max_x, max_y = boundary.bounds
    
    # 1. Initialize points randomly within the bounding box, then filter
    points = []
    while len(points) < n_points:
        p = np.random.uniform([min_x, min_y], [max_x, max_y])
        if boundary.contains(Point(p)):
            points.append(p)
    points = np.array(points)

    for i in range(iterations):
        # 2. Generate Voronoi diagram
        # We use a large envelope for shapely's voronoi to ensure it covers the boundary
        points_multi = MultiPoint(points)
        regions = voronoi_polygons(points_multi, extend_to=boundary.envelope)
        
        new_points = []
        
        # 3. Clip each region with the boundary and find the centroid
        # voronoi_polygons returns regions in a non-deterministic order. 
        # We must map them back to the original points.
        for region in regions.geoms:
            # Intersect the Voronoi cell with our constrained polygon
            clipped_cell = region.intersection(boundary)
            
            if not clipped_cell.is_empty:
                # Find which point belongs to this cell
                # (Simple way: check which of our points is inside this cell)
                # For Lloyd's, we just need the centroids of all clipped cells
                centroid = clipped_cell.centroid
                new_points.append([centroid.x, centroid.y])
        
        new_points = np.array(new_points)
        
        # In rare cases of clipping errors, ensure we have the right count
        if len(new_points) != n_points:
            # Fallback: keep old points or jitter
            break

        # 4. Check for convergence
        shift = np.mean(np.linalg.norm(new_points - points, axis=1))
        points = new_points
        
        if shift < tolerance:
            break
    print(f"Stopping after {i} iterations with average shift {shift:.4f}.")  
    regions_cropped = intersect_collection_with_polygon(regions, boundary)      
    return points, regions_cropped


def anisotropic_lloyd(boundary, n_points, v_vector, s_factor=1.5, iterations=100):
    """
    s_factor: How much to stretch spacing along the flow. 
              (e.g., 2.0 means spacing is twice as large along flow than across it)
    """
    #Rotation matrix
    angle_rad = np.arctan2(v_vector[1], v_vector[0])
    angle_deg = np.degrees(angle_rad)
    
    # Rotate so flow is on X, then scale X by 1/s_factor
    temp_poly = affinity.rotate(boundary, -angle_deg, origin=(0,0))
    comp_poly = affinity.scale(temp_poly, xfact=1.0/s_factor, yfact=1.0, origin=(0,0))
    
    # Run standard Lloyd's in the compressed space
    comp_points, comp_regions = lloyd_algorithm(comp_poly, n_points, iterations=iterations)
    

    # Transform points back to physical space
    phys_points = comp_points.copy()
    phys_points[:, 0] *= s_factor  # Decompress X
    
    # Rotation matrix
    c, s = np.cos(angle_rad), np.sin(angle_rad)
    R = np.array(((c, -s), (s, c)))
    phys_points = (R @ phys_points.T).T
    
    # Transform regions back
    phys_regions_list = []
    for cell in comp_regions.geoms:
        # Scale back, then rotate back
        rescaled = affinity.scale(cell, xfact=s_factor, yfact=1.0, origin=(0,0))
        rotated = affinity.rotate(rescaled, angle_deg, origin=(0,0))
        phys_regions_list.append(rotated)
        
    return phys_points, GeometryCollection(phys_regions_list)

# ---------------------------------------------------------------------------
# Flow-biased CVT: analytical centroids for rho(x) = exp(k . x)
#
# Lemma 1 of the notes (Fast_Gradient_Based_Framework..., Appendix B) gives the
# weighted centroid of a polygon in closed form as a boundary integral, so the
# Lloyd iteration below needs no Monte-Carlo sampling of the density.
# Algorithm 1 picks the sharpness beta.
# ---------------------------------------------------------------------------

def _centroid_first_order(poly: Polygon, k: np.ndarray):
    """planning tool: centroid under exp(k . x) to first order in k, z0 + Cov k
    (area moments from the shoelace sums, in a frame at the centroid)."""
    c0 = np.array(poly.centroid.coords)[0]
    A = Sx = Sy = Sxx = Syy = Sxy = 0.0
    for ring in [poly.exterior] + list(poly.interiors):
        p = np.asarray(ring.coords, float) - c0
        x0, y0, x1, y1 = p[:-1, 0], p[:-1, 1], p[1:, 0], p[1:, 1]
        a = x0 * y1 - x1 * y0
        A += a.sum() / 2.0
        Sx += ((x0 + x1) * a).sum() / 6.0
        Sy += ((y0 + y1) * a).sum() / 6.0
        Sxx += ((x0 ** 2 + x0 * x1 + x1 ** 2) * a).sum() / 12.0
        Syy += ((y0 ** 2 + y0 * y1 + y1 ** 2) * a).sum() / 12.0
        Sxy += ((x0 * y1 + 2 * x0 * y0 + 2 * x1 * y1 + x1 * y0) * a).sum() / 24.0
    mx, my = Sx / A, Sy / A
    cov = np.array([[Sxx / A - mx * mx, Sxy / A - mx * my],
                    [Sxy / A - mx * my, Syy / A - my * my]])
    return c0 + np.array([mx, my]) + cov @ np.asarray(k, float)


def compute_exp_centroid(poly: Polygon, k: np.ndarray):
    """Weighted centroid of `poly` under the density rho(x) = exp(k . x).

    Lemma 1: the divergence theorem turns both integrals in
    z = int_V x rho / int_V rho into sums of per-edge terms, exactly. `poly`
    must be oriented CCW (holes CW) -- see `_oriented`. Exact for any simple
    polygon, convex or not; k = 0 falls back to the geometric centroid.
    """
    if np.allclose(k, 0):
        return np.array(poly.centroid.coords)[0]
    # planning tool: for |k| diam < 1e-4 the O(|k|) parts of the edge sums
    # cancel (centroid error ~ eps / (|k|^2 L), 0.4 m at |k| = 1e-8 1/m); the
    # first-order expansion z0 + Cov k is exact to O(|k|^2 L^3) there
    minx, miny, maxx, maxy = poly.bounds
    if np.linalg.norm(k) * np.hypot(maxx - minx, maxy - miny) < 1e-4:
        return _centroid_first_order(poly, k)

    rings = [poly.exterior] + list(poly.interiors)
    all_coords = []
    for ring in rings:
        all_coords.append(np.array(ring.coords))
    f_max = np.max([np.dot(c, k) for c in all_coords])

    num_sum = np.zeros(2)
    den_sum = 0.0

    for ring in rings:
        p = np.array(ring.coords)
        p_curr = p[:-1]
        p_next = p[1:]
        f_curr = np.dot(p_curr, k)
        f_next = np.dot(p_next, k)
        df = f_next - f_curr
        # exp is taken relative to max_i (k . P_i): the shift cancels in the
        # ratio num/den and keeps exp() from overflowing at large beta
        ef_curr = np.exp(f_curr - f_max)
        ef_next = np.exp(f_next - f_max)
        dx = p_next[:, 0] - p_curr[:, 0]
        dy = p_next[:, 1] - p_curr[:, 1]
        dp_perp = np.column_stack([dy, -dx])
        W = np.dot(dp_perp, k)

        I0 = np.zeros_like(df)
        I1 = np.zeros_like(df)
        # planning tool: below |df| = 1e-3 the closed forms cancel (I1 divides
        # a difference of order df^2 by df^2; at df = 1e-6 the centroid came out
        # kilometres off and the CVT generators collapsed onto one point), so
        # those edges use the Taylor series of the same integrals
        mask = np.abs(df) > 1e-3
        I0[mask] = (ef_next[mask] - ef_curr[mask]) / df[mask]
        I1[mask] = (ef_next[mask] * (df[mask] - 1) + ef_curr[mask]) / (df[mask]**2)
        s = df[~mask]
        I0[~mask] = ef_curr[~mask] * (1 + s / 2 + s**2 / 6 + s**3 / 24)
        I1[~mask] = ef_curr[~mask] * (0.5 + s / 3 + s**2 / 8 + s**3 / 30)

        p_term = (p_curr * I0[:, np.newaxis]) + ((p_next - p_curr) * I1[:, np.newaxis])
        num_part = (W[:, np.newaxis] * p_term) - (dp_perp * I0[:, np.newaxis])
        den_part = W * I0
        num_sum += np.sum(num_part, axis=0)
        den_sum += np.sum(den_part)

    return num_sum / den_sum


def compute_exp_centroids(polys, k):
    """`compute_exp_centroid` of every polygon of `polys` at once, (n, 2).

    planning tool (T3, speed-up F): the Lloyd passes of the start layout spent
    almost all their time in the per-cell function (25-38 s per layout).  The
    same per-edge terms of Lemma 1 -- the exp shifted by each polygon's own
    max_i k . P_i, the Taylor series below |df| = 1e-3 -- are evaluated for the
    edges of all polygons in one go and summed per polygon (`np.bincount`):
    the sums run in another order, so a centroid differs from the per-cell one
    at round-off (<= 1.3e-10 m after a whole layout).  k = 0 gives the
    geometric centroids (as the per-cell function), a polygon with
    |k| diam < 1e-4 the first-order form `_centroid_first_order`.  Polygons
    must be oriented as `compute_exp_centroid` needs (`_oriented`: CCW
    exterior, CW holes); unlike the per-cell function this also handles cells
    with holes.
    """
    polys = np.asarray(polys, dtype=object).ravel()
    n = polys.size
    k = np.asarray(k, dtype=float)
    if n == 0:
        return np.zeros((0, 2))
    if np.allclose(k, 0):
        return shapely.get_coordinates(shapely.centroid(polys))
    out = np.empty((n, 2))
    bounds = shapely.bounds(polys)
    small = (np.linalg.norm(k) * np.hypot(bounds[:, 2] - bounds[:, 0],
                                          bounds[:, 3] - bounds[:, 1]) < 1e-4)
    for i in np.flatnonzero(small):
        out[i] = _centroid_first_order(polys[i], k)
    big = np.flatnonzero(~small)
    if big.size == 0:
        return out
    rings, owner = shapely.get_rings(polys[big], return_index=True)
    xy, ring_of = shapely.get_coordinates(rings, return_index=True)
    poly_of = owner[ring_of]                      # (vertices,) index into `big`
    f = xy @ k
    f_max = np.full(big.size, -np.inf)
    np.maximum.at(f_max, poly_of, f)
    # an edge joins two consecutive vertices of one ring (the rings are closed)
    e = np.flatnonzero(ring_of[:-1] == ring_of[1:])
    pe = poly_of[e]
    p_curr, p_next = xy[e], xy[e + 1]
    f_curr, f_next = f[e], f[e + 1]
    df = f_next - f_curr
    ef_curr = np.exp(f_curr - f_max[pe])
    ef_next = np.exp(f_next - f_max[pe])
    dx = p_next[:, 0] - p_curr[:, 0]
    dy = p_next[:, 1] - p_curr[:, 1]
    dp_perp = np.column_stack([dy, -dx])
    W = dp_perp @ k
    I0 = np.zeros_like(df)
    I1 = np.zeros_like(df)
    mask = np.abs(df) > 1e-3
    d = df[mask]
    I0[mask] = (ef_next[mask] - ef_curr[mask]) / d
    I1[mask] = (ef_next[mask] * (d - 1) + ef_curr[mask]) / (d ** 2)
    s = df[~mask]
    ec = ef_curr[~mask]
    I0[~mask] = ec * (1 + s / 2 + s ** 2 / 6 + s ** 3 / 24)
    I1[~mask] = ec * (0.5 + s / 3 + s ** 2 / 8 + s ** 3 / 30)
    p_term = p_curr * I0[:, np.newaxis] + (p_next - p_curr) * I1[:, np.newaxis]
    num = W[:, np.newaxis] * p_term - dp_perp * I0[:, np.newaxis]
    den = np.bincount(pe, weights=W * I0, minlength=big.size)
    out[big, 0] = np.bincount(pe, weights=num[:, 0], minlength=big.size) / den
    out[big, 1] = np.bincount(pe, weights=num[:, 1], minlength=big.size) / den
    return out


def get_halfplane_representation(poly: Polygon):
    """
    Converts a convex polygon into a set of normalized outward normals n_k
    and offsets c_k such that n_k . x + c_k <= 0 for the interior.
    """
    coords = np.array(poly.exterior.coords)
    p_curr = coords[:-1]
    p_next = coords[1:]

    # Vectors along edges
    edges = p_next - p_curr
    # Scaled outward normals (dy, -dx) assuming CCW
    normals = np.column_stack([edges[:, 1], -edges[:, 0]])

    # Normalize normals so that the distance constraint is in physical units
    norms = np.linalg.norm(normals, axis=1)
    n_k = normals / norms[:, np.newaxis]

    # Since n_k . P_i + c_k = 0 on the edge, c_k = -n_k . P_i
    c_k = -np.einsum('ij,ij->i', n_k, p_curr)

    return n_k, c_k


def _oriented(poly: Polygon) -> Polygon:
    """CCW exterior, CW holes -- the orientation both formulae above assume."""
    return orient(poly, sign=1.0)


def _clearance(poly: Polygon):
    """f(z) -> distance from z to the cell boundary, positive inside.

    The half-plane form of Algorithm 1 is exact for a convex cell. A Voronoi
    cell clipped against a *non-convex* property boundary can itself be
    non-convex, and then the edge lines are no longer supporting lines; that
    case falls back to the true boundary distance, which coincides with
    min_k -(n_k . z + c_k) whenever the cell is convex.
    """
    if poly.equals(poly.convex_hull):
        n_k, c_k = get_halfplane_representation(poly)
        return lambda z: float(np.min(-(n_k @ np.asarray(z) + c_k)))
    ring = poly.exterior
    return lambda z: (1.0 if poly.contains(Point(z)) else -1.0) * ring.distance(Point(z))


def compute_maximal_beta_global(cells, v, delta=0.1, beta_upper=20.0):
    """
    Implementation of Algorithm 1 to find the largest beta such that the
    weighted centroid z(-beta*v) stays within the cell with margin delta.

    Parameters:
    cells: list of shapely.geometry.Polygon
    v: np.ndarray direction vector (2,)
    delta: float, margin distance (the notes use delta = d_min / 2)
    beta_upper: float, max search bound for root finder

    beta is returned in 1/m: the density is exp(-beta * x . v_hat) with x in
    metres, so beta is a physical sharpness, not a dimensionless one.
    """
    # Ensure v is unit vector
    v_unit = v / np.linalg.norm(v)
    beta_max_global = np.inf

    for i, poly in enumerate(cells):
        poly = _oriented(poly)
        clearance = _clearance(poly)

        def distance_constraint(beta):
            # Algorithm uses k = -beta * v
            k = -beta * v_unit
            z_beta = compute_exp_centroid(poly, k)

            # Distance from z to edge k is -(n_k . z + c_k)
            # We want min_k (distance_k) - delta
            return clearance(z_beta) - delta

        # Check safety at beta = 0 (geometric centroid)
        if distance_constraint(0) <= 0:
            beta_max_cell = 0.0
        else:
            # Check if root exists in [0, beta_upper]
            # Since the centroid moves toward the edge as beta increases,
            # distance_constraint is generally monotonically decreasing.
            if distance_constraint(beta_upper) > 0:
                beta_max_cell = beta_upper
            else:
                # Find root where distance_constraint(beta) == 0
                beta_max_cell = brentq(distance_constraint, 0, beta_upper)

        beta_max_global = min(beta_max_global, beta_max_cell)

    return beta_max_global


def _sample_points_in_polygon(boundary, n_points, rng):
    """n_points drawn uniformly inside `boundary` by rejection."""
    min_x, min_y, max_x, max_y = boundary.bounds
    if n_points <= 0:
        return np.zeros((0, 2))
    pts = []
    while len(pts) < n_points:
        batch = rng.uniform([min_x, min_y], [max_x, max_y], (4 * n_points, 2))
        keep = shapely.contains_xy(boundary, batch[:, 0], batch[:, 1])
        pts.extend(batch[keep])
    return np.array(pts[:n_points])


def _voronoi_cells(points, boundary):
    """Voronoi cells of `points` clipped to `boundary`, in the order of `points`.

    Returns (cells, indices) where cells[indices[i]] is the cell of points[i].
    """
    raw = voronoi_polygons(shapely.multipoints(points), extend_to=boundary.envelope)
    clipped = shapely.intersection(shapely.get_parts(raw), boundary)
    # keep polygons only (a degenerate clip can yield a point or a line)
    clipped = clipped[shapely.get_type_id(clipped) == 3]
    clipped = np.array([_oriented(c) for c in clipped], dtype=object)
    idx = shapely.STRtree(clipped).nearest(shapely.points(points))
    return clipped, idx


def _lloyd_pass(boundary, points, k, iterations, tolerance, label="", n_fixed=0):
    """Lloyd iterations under rho(x) = exp(k . x), with analytical centroids.

    The first `n_fixed` generators never move (planning tool: pilot boreholes).

    planning tool (T3, speed-up F): the centroids of a pass come from
    `compute_exp_centroids` (all cells at once) instead of one
    `compute_exp_centroid` call per cell: round-off only (<= 1.3e-10 m), the
    same number of passes, 2-3x faster layouts."""
    shift = np.inf
    for i in range(iterations):
        cells, idx = _voronoi_cells(points, boundary)
        new_points = compute_exp_centroids(cells[idx], k)
        new_points[:n_fixed] = points[:n_fixed]
        shift = np.mean(np.linalg.norm(new_points - points, axis=1))
        points = new_points
        if shift < tolerance:
            print(f"  CVT{label}: converged at iteration {i} (shift {shift:.2e} m)")
            break
    else:
        print(f"  CVT{label}: stopped after {iterations} iterations "
              f"(shift {shift:.2e} m)")
    cells, idx = _voronoi_cells(points, boundary)
    return points, cells, idx


def _min_separation(points):
    d = np.linalg.norm(points[:, None] - points[None], axis=2)
    np.fill_diagonal(d, np.inf)
    return float(d.min())


def _layout_margin(points, cells, idx, delta, n_fixed=0):
    """How far the tightest generator sits inside its own cell, less `delta`.

    >= 0 means every borehole keeps a `delta` clearance to its cell boundary,
    hence neighbours are >= 2*delta apart (they lie `delta` either side of the
    bisector they share) and every cell survives the `delta` buffer that
    `create_buffered_linear_constraints` applies.
    """
    pairs = list(zip(points, idx))[n_fixed:]   # fixed generators: placed by the user
    if not pairs:
        return 0.0
    free_idx = np.asarray(idx)[n_fixed:]
    if len(np.unique(free_idx)) < len(free_idx):
        return -np.inf      # planning tool: two free generators share a cell (merged points)
    return min(_clearance(cells[j])(p) for p, j in pairs) - delta


def weighted_lloyd_algorithm(boundary, n_points, v_vector, beta="auto", iterations=50,
                             tolerance=1e-3, delta=0.0, beta_upper=20.0,
                             beta_rounds=8, seed=None, fixed_points=None,
                             start_points=None):
    """Flow-biased CVT layout for `n_points` boreholes inside `boundary`.

    The density is rho(x) = exp(-beta * x . v_hat) (Eq. 54 of the notes): cells
    pack more tightly upstream, so more boreholes fit where the groundwater has
    not yet been warmed. Centroids come from Lemma 1 in closed form -- there is
    no Monte-Carlo sampling of rho, and hence no sampling noise.

    beta : float | "auto"
        A number is used as given, in **1/m** (x . v_hat is a distance in
        metres). "auto" sizes it from `delta`, the margin each borehole must
        keep to its own cell boundary -- pass delta = d_min / 2 and the layout
        respects the minimum borehole separation.

        Algorithm 1 (`compute_maximal_beta_global`) answers that question for a
        *fixed* tessellation, but the tessellation itself moves with beta: at
        the beta it returns, the sharpened cells are smaller than the ones it
        was handed, and the margin can be lost. So its answer is used as the
        upper bracket and `beta_rounds` bisection steps walk it down to the
        largest beta whose *converged* layout still clears `delta`. Each step
        is one Lloyd run and the last feasible layout is what is returned.

    fixed_points : (k, 2) generators that never move (planning tool: pilot
        boreholes); they are the first k of the returned points.

    start_points : (n_points - k, 2) start positions of the free generators
        (planning tool: the BHE table as the start of the CVT) instead of
        `n_points - k` random points; `seed` is then not used.  None (the
        default) draws them as before, bit for bit.

    Returns (points, GeometryCollection of cells in point order, beta).
    """
    rng = np.random.default_rng(seed)
    norm = np.linalg.norm(v_vector)
    v_unit = np.asarray(v_vector, float) / norm if norm > 1e-12 else np.zeros(2)

    fixed = (np.zeros((0, 2)) if fixed_points is None
             else np.asarray(fixed_points, float).reshape(-1, 2))
    nf = len(fixed)
    if nf > n_points:
        raise ValueError("more fixed points than boreholes")
    if start_points is None:
        points = np.vstack([fixed, _sample_points_in_polygon(boundary, n_points - nf, rng)])
    else:
        start = np.asarray(start_points, float).reshape(-1, 2)
        if len(start) != n_points - nf:
            raise ValueError(f"{len(start)} start points for {n_points - nf} free generators")
        points = np.vstack([fixed, start])

    # Uniform-density pass first: it is the tessellation Algorithm 1 needs, the
    # beta = 0 fallback, and a warm start for every weighted pass.
    base, cells, idx = _lloyd_pass(boundary, points, np.zeros(2),
                                   iterations, tolerance, label=" (beta=0)",
                                   n_fixed=nf)
    layout = (base, cells, idx)

    def run(b):
        return _lloyd_pass(boundary, base, -b * v_unit, iterations, tolerance,
                           label=f" (beta={b:.4f})", n_fixed=nf)

    if norm <= 1e-12:
        if isinstance(beta, str) or beta != 0.0:
            print("  CVT: no advection direction -- falling back to beta = 0")
        beta = 0.0
    elif isinstance(beta, str):
        if beta.strip().lower() != "auto":
            raise ValueError(f"beta must be a number or 'auto', got {beta!r}")
        free_cells = [cells[j] for j in idx[nf:]] or list(cells)
        hi = compute_maximal_beta_global(free_cells, v_unit, delta=delta,
                                         beta_upper=beta_upper)
        print(f"  CVT: Algorithm 1 on the uniform tessellation gives "
              f"beta_max = {hi:.4f} 1/m (delta = {delta:g} m)")
        if _layout_margin(base, cells, idx, delta, n_fixed=nf) < 0:
            print(f"  CVT: WARNING even the uniform layout is inside its own "
                  f"{delta:g} m margin -- {n_points} boreholes may not fit; "
                  f"using beta = 0")
            beta = 0.0
        else:
            beta, lo, r = 0.0, 0.0, -1
            for r in range(beta_rounds):
                trial = hi if r == 0 else 0.5 * (lo + hi)
                if trial <= 0.0:
                    break
                cand = run(trial)
                margin = _layout_margin(*cand, delta, n_fixed=nf)
                print(f"  CVT: beta = {trial:.4f} 1/m -> tightest clearance "
                      f"{margin + delta:.3f} m ({'ok' if margin >= 0 else 'too tight'})")
                if margin >= 0:
                    beta, layout, lo = trial, cand, trial
                    if r == 0:
                        break       # Algorithm 1's own answer already holds
                else:
                    hi = trial
            print(f"  CVT: beta = {beta:.4f} 1/m after {r + 1} layout(s)")
    else:
        beta = float(beta)
        if beta < 0:
            raise ValueError(f"beta must be >= 0, got {beta}")
        if beta > 0:
            layout = run(beta)

    points, cells, idx = layout
    if delta > 0:
        sep = _min_separation(points)
        if sep < 2 * delta - 1e-6:
            print(f"  CVT: WARNING closest pair is {sep:.3f} m apart, under the "
                  f"{2 * delta:.3f} m the margin delta = {delta:g} m implies")

    return points, GeometryCollection(cells[idx].tolist()), beta


def get_meshgrid_within_polygon(poly, spacing):
    """
    Generates a grid of points within a shapely polygon.
    
    poly: shapely.geometry.Polygon
    spacing: float (distance between grid points)
    
    Returns: (N, 2) numpy array of valid coordinates
    """
    # 1. Get the bounding box of the polygon
    minx, miny, maxx, maxy = poly.bounds
    
    # 2. Create the 1D arrays for x and y
    x_coords = np.arange(minx, maxx + spacing, spacing)
    y_coords = np.arange(miny, maxy + spacing, spacing)
    
    # 3. Create the 2D meshgrid
    xv, yv = np.meshgrid(x_coords, y_coords)
    
    # 4. Flatten the meshgrid into a list of potential points
    # We keep them as separate x and y arrays for vectorized processing
    points_x = xv.ravel()
    points_y = yv.ravel()
    
    # 5. Use vectorized 'contains_xy' to filter points inside the polygon
    # This is much faster than Point(x,y) objects in a loop
    mask = contains_xy(poly, points_x, points_y)
    
    # 6. Return the valid points as (N, 2)
    valid_points = np.column_stack((points_x[mask], points_y[mask]))
    
    return valid_points


def get_linear_constraints(regions):
    """
    Converts a list of convex polygons into linear constraints Ax <= b.
    
    Returns:
        A_blocks: List of matrices [A_1, A_2, ..., A_N]
        b_blocks: List of vectors [b_1, b_2, ..., b_N]
    """
    A_blocks = []
    b_blocks = []

    # Handle GeometryCollection or list of polygons
    if isinstance(regions, GeometryCollection):
        polygons = list(regions.geoms)
    else:
        polygons = regions

    for poly in polygons:
        # Get exterior coordinates (x, y)
        # Shapely repeats the first point at the end; we use that to close the edges
        coords = np.array(poly.exterior.coords)
        
        Ak = []
        bk = []
        
        for i in range(len(coords) - 1):
            p1 = coords[i]
            p2 = coords[i+1]
            
            # Edge vector
            dx, dy = p2 - p1
            
            # Normal vector (pointing outward for a CCW polygon)
            # Inequality: n_x * x + n_y * y <= c
            # For CCW: normal is (dy, -dx)
            nx = dy
            ny = -dx
            
            # Calculate c by plugging in one of the vertices
            c = nx * p1[0] + ny * p1[1]
            
            # Verify inward vs outward: 
            # Check the centroid. If nx*cx + ny*cy > c, flip the sign.
            centroid = poly.centroid
            if nx * centroid.x + ny * centroid.y > c:
                nx, ny, c = -nx, -ny, -c
                
            Ak.append([nx, ny])
            bk.append(c)
            
        A_blocks.append(np.array(Ak))
        b_blocks.append(np.array(bk))
        
    return A_blocks, b_blocks

def assemble_global_system(A_blocks, b_blocks):
    """
    Assembles local A_k*p^k <= b_k into a global system A*p_flat <= b.
    p_flat = [x1, y1, x2, y2, ..., xN, yN]
    """
    total_constraints = sum(A.shape[0] for A in A_blocks)
    n_points = len(A_blocks)
    
    A_global = np.zeros((total_constraints, n_points * 2))
    b_global = np.concatenate(b_blocks)
    
    current_row = 0
    for k, Ak in enumerate(A_blocks):
        rows = Ak.shape[0]
        # Place Ak in the block diagonal for x_k and y_k
        A_global[current_row : current_row + rows, 2*k : 2*k + 2] = Ak
        current_row += rows
        
    return A_global, b_global

def _mixed_buffer_halfspaces(poly, property_polygon, delta_bhe_half, delta_neigh,
                              boundary_tol):
    """Per-edge halfspace form of `poly`, narrowed by two different margins.

    `poly` must be convex (a Voronoi cell clipped to a convex property is).
    Each edge is buffered by `delta_neigh` if it coincides with the property
    boundary (`property_polygon.boundary`, exterior and any holes), else by
    `delta_bhe_half` -- an internal Voronoi bisector shared with a neighbour.

    Returns an (M, 3) array of rows [a, b, c] meaning a*x + b*y + c <= 0, the
    convention `scipy.spatial.HalfspaceIntersection` wants; (a, b) is a unit
    outward normal, so c is in the same physical units as the two margins.
    """
    poly = orient(poly, sign=1.0)
    coords = np.array(poly.exterior.coords)
    centroid = np.array(poly.centroid.coords[0])
    boundary = property_polygon.boundary
    rows = []
    for p1, p2 in zip(coords[:-1], coords[1:]):
        edge = p2 - p1
        length = np.linalg.norm(edge)
        if length < 1e-9:
            continue
        n = np.array([edge[1], -edge[0]]) / length
        c = float(n @ p1)
        if n @ centroid > c:
            n, c = -n, -c
        mid = 0.5 * (p1 + p2)
        on_property_boundary = boundary.distance(Point(mid)) < boundary_tol
        buf = delta_neigh if on_property_boundary else delta_bhe_half
        rows.append([n[0], n[1], -(c - buf)])
    return np.array(rows)


def _chebyshev_center(halfspaces):
    """Interior point of the halfspace intersection, or None if it is empty.

    `HalfspaceIntersection` needs a strictly interior point to start from;
    the original cell's centroid need not still be interior once its edges
    have been buffered by different amounts, so it is found by LP instead
    (maximise the radius r of a ball a*x + b*y + r <= c fits inside, (a, b)
    already unit vectors).
    """
    A = halfspaces[:, :2]
    b = -halfspaces[:, 2]
    norms = np.linalg.norm(A, axis=1)
    A_ub = np.column_stack([A, norms])
    res = linprog(c=[0.0, 0.0, -1.0], A_ub=A_ub, b_ub=b,
                  bounds=[(None, None), (None, None), (0, None)])
    if not res.success or res.x[2] < 1e-9:
        return None
    return res.x[:2]


def _polygon_from_halfspaces(halfspaces):
    """The (convex) polygon bounded by a set of halfspaces, or an empty
    Polygon if their intersection is empty or degenerate."""
    interior = _chebyshev_center(halfspaces)
    if interior is None:
        return Polygon()
    pts = HalfspaceIntersection(halfspaces, interior).intersections
    if len(pts) < 3:
        return Polygon()
    hull = ConvexHull(pts)
    return Polygon(pts[hull.vertices])


def create_buffered_linear_constraints(regions, delta_bhe, property_polygon,
                                       delta_neigh=None, boundary_tol=1e-6):
    """
    Narrows each region inward and returns a scipy LinearConstraint's (A, b).

    Two different margins apply, depending on which edge of the cell is being
    buffered:
      - an edge shared with a neighbouring cell (an internal Voronoi
        bisector) is buffered by `delta_bhe / 2`, so two boreholes in
        adjacent cells end up `delta_bhe` apart (delta either side of the
        bisector they share);
      - an edge that coincides with the property boundary is buffered by the
        full `delta_neigh`, the minimum clearance a borehole must keep to the
        property line itself.

    regions: shapely GeometryCollection (or list) of N convex polygons
    delta_bhe: float, minimum BHE-to-BHE separation (formerly `d_min`)
    property_polygon: shapely Polygon the regions were clipped to -- used to
        tell a boundary edge from an internal one
    delta_neigh: float, minimum BHE-to-property-boundary clearance. Defaults
        to `delta_bhe / 2`, i.e. no boundary edge is treated specially.
    """
    if delta_neigh is None:
        delta_neigh = delta_bhe / 2

    polys = list(regions.geoms) if isinstance(regions, GeometryCollection) else regions

    buffered_polygons = []
    for poly in polys:
        halfspaces = _mixed_buffer_halfspaces(
            poly, property_polygon, delta_bhe / 2, delta_neigh, boundary_tol)
        narrowed_poly = _polygon_from_halfspaces(halfspaces)

        if narrowed_poly.is_empty:
            raise ValueError("Buffer distance is too large; one of the regions has disappeared.")

        buffered_polygons.append(narrowed_poly)

    # Use the existing functions to get A and b
    A_list, b_list = get_linear_constraints(buffered_polygons)
    A_global, b_global = assemble_global_system(A_list, b_list)

    # Form: lb <= A @ p <= ub
    # We want A @ p <= b_global, so lb = -inf

    return A_global, b_global, buffered_polygons

def discretize_polygon_exterior(poly, spacing=None, num_points=None):
    """
    Discretizes the exterior boundary of a polygon.
    
    Parameters:
        poly: shapely.geometry.Polygon
        spacing: float, distance between points (e.g. 1.0 meters)
        num_points: int, total number of points desired
        
    Returns: (N, 2) numpy array of coordinates
    """
    line = poly.exterior
    length = line.length
    
    if spacing is not None:
        # Create distances: 0, spacing, 2*spacing, ...
        distances = np.arange(0, length, spacing)
    elif num_points is not None:
        # Create exactly N points from 0 to length
        distances = np.linspace(0, length, num_points)
    else:
        raise ValueError("Must provide either 'spacing' or 'num_points'")

    # Vectorized interpolation (Shapely 2.0+)
    points = line_interpolate_point(line, distances)
    
    # Convert to numpy array (N, 2)
    return get_coordinates(points)

# Usage
# A_list, b_list = get_linear_constraints(regions)
# A_global, b_global = assemble_global_system(A_list, b_list)

# To verify for a flattened position vector p_flat:
# is_inside = np.all(A_global @ p_flat <= b_global + 1e-9)

if __name__ =="__main__":

    ##### E-shaped polygon test #####
    #voronoi_creator = Voronoi_creator()
    e_polygon_coords = [
        (0, 0),    # Bottom-Left (Start of backbone)
        (50, 0),   # Tip of Bottom Leg (Bottom-Right)
        (50, 10),  # Top of Bottom Leg
        (20, 10),  # Re-entrant corner 1 (Back into the gap)
        (20, 25),  # Re-entrant corner 2 (Start of Middle Leg)
        (50, 25),  # Tip of Middle Leg (Bottom)
        (50, 35),  # Tip of Middle Leg (Top)
        (20, 35),  # Re-entrant corner 3 (Back into the gap)
        (20, 50),  # Re-entrant corner 4 (Start of Top Leg)
        (50, 50),  # Tip of Top Leg (Bottom)
        (50, 60),  # Tip of Top Leg (Top-Right)
        (0, 60),   # Top-Left (Top of backbone)
        (0, 0)     # Close the polygon
    ]
    polygon = sg.Polygon(e_polygon_coords)
    convex_decompositions = decompose_to_convex(polygon)
    for poly in convex_decompositions:
        x, y = poly.exterior.xy
        plt.fill(x, y, alpha=0.5)
    plt.show()


    ##### L-shaped polygon with hole test #####
    # l_polygon_coords = [
    #     (0, 0),    # Bottom-Left
    #     (60, 0),   # Bottom-Right (End of horizontal leg)
    #     (60, 20),  # Top of horizontal leg tip
    #     (20, 20),  # Inner Corner (Re-entrant corner)
    #     (20, 60),  # Top-Right of vertical leg
    #     (0, 60),   # Top-Left
    #     (0, 0)     # Close the polygon
    # ]

    # # The inner exclusion zone (Rectangle)
    # inner_rect_coords = [
    #     (5, 10),   # Bottom-Left
    #     (15, 10),  # Bottom-Right
    #     (15, 50),  # Top-Right
    #     (5, 50),   # Top-Left
    #     (5, 10)    # Close the polygon
    # ]

    # # Create the shapely Polygon with the hole
    # # The `Polygon` constructor takes the exterior ring as the first argument
    # # and a list of interior rings (holes) as the second argument.
    # omega_with_hole = sg.Polygon(l_polygon_coords, [inner_rect_coords])
    # convex_decompositions = decompose_to_convex(omega_with_hole)
    # for poly in convex_decompositions:
    #     x, y = poly.exterior.xy
    #     plt.fill(x, y, alpha=0.5)
    # plt.show()
